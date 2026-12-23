//! OAuth client for the configured Gateway only. IdP credentials stay in the browser.
mod browser;
mod lease;
mod transport;
mod vault;
use crate::connection::{Response, failure};
use base64::{Engine as _, engine::general_purpose::URL_SAFE_NO_PAD};
use gatefinch_core::catalog::Scope;
use lease::ProfileKey;
use reqwest::{Client, Url};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{path::Path, sync::Arc, time::Duration};
use tokio::{sync::Mutex, time::Instant};
use uuid::Uuid;
use vault::Vault;

const CLIENT: &str = "gatefinch-sidecar";
fn challenge(input: &str) -> String {
    URL_SAFE_NO_PAD.encode(Sha256::digest(input.as_bytes()))
}
fn random() -> String {
    format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple())
}

#[derive(Clone, Copy)]
pub enum Error {
    Browser,
    LoginTimeout,
    LoginDenied,
    ProviderUnavailable,
    Vault,
    InUse,
    Network,
    Discovery,
    Login,
    Changed,
}
impl Error {
    pub fn response(self) -> Response {
        let (code, next) = match self {
            Self::Browser => ("browser_unavailable", "check_default_browser"),
            Self::LoginDenied => ("login_denied", "check_organization_and_account"),
            Self::ProviderUnavailable => ("login_unavailable", "retry_login_later"),
            Self::LoginTimeout => ("login_timeout", "open_login"),
            Self::InUse => (
                "profile_in_use",
                "close_other_sidecar_or_use_another_profile",
            ),
            Self::Vault => (
                "credential_store_unavailable",
                "unlock_store_or_use_session_only",
            ),
            Self::Network => ("gateway_unavailable", "check_gateway_connection"),
            Self::Discovery => ("invalid_discovery", "check_gateway_origin_and_metadata"),
            Self::Login => ("login_required", "open_login"),
            Self::Changed => ("identity_changed", "open_login"),
        };
        failure(code, next, false)
    }
}
#[derive(Serialize, Deserialize)]
struct Saved {
    issuer: String,
    subject: String,
    refresh_token: String,
}

#[derive(Deserialize)]
struct Tokens {
    #[serde(flatten)]
    saved: Saved,
    access_token: String,
    expires_in: u64,
    scope: String,
    token_type: String,
}
#[derive(Clone)]
pub struct Team {
    origin: String,
    resource: String,
    http: Client,
    profile: ProfileKey,
}

async fn body<T: serde::de::DeserializeOwned>(
    request: reqwest::RequestBuilder,
) -> Result<T, Error> {
    let mut res = request
        .timeout(Duration::from_secs(6))
        .send()
        .await
        .map_err(|_| Error::Network)?;
    if res.status().is_client_error() {
        return Err(Error::Login);
    }
    if !res.status().is_success() {
        return Err(Error::Network);
    }
    let mut bytes = vec![];
    while let Some(chunk) = res.chunk().await.map_err(|_| Error::Network)? {
        if bytes.len() + chunk.len() > 65536 {
            return Err(Error::Discovery);
        }
        bytes.extend_from_slice(&chunk);
    }
    serde_json::from_slice(&bytes).map_err(|_| Error::Discovery)
}

impl Team {
    pub fn new(
        resource: &str,
        ca: Option<&Path>,
        memory: bool,
        label: Option<&str>,
    ) -> Result<Self, &'static str> {
        let endpoint = Url::parse(resource).map_err(|_| "invalid Gateway address")?;
        let origin = endpoint.origin().ascii_serialization();
        if endpoint.scheme() != "https" || format!("{origin}/mcp") != resource {
            return Err("supply a canonical HTTPS Gateway address ending in /mcp");
        }
        let mut http = Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .connect_timeout(Duration::from_secs(3));
        if let Some(path) = ca {
            let bytes = std::fs::read(path).map_err(|_| "cannot read CA certificate")?;
            http = http.add_root_certificate(
                reqwest::Certificate::from_pem(&bytes).map_err(|_| "invalid CA certificate")?,
            );
        }
        Ok(Self {
            http: http.build().map_err(|_| "cannot initialize HTTPS")?,
            origin,
            resource: resource.into(),
            profile: ProfileKey::new(resource, memory, label)?,
        })
    }

    async fn discover(&self) -> Result<Url, Error> {
        let origin = &self.origin;
        let resource: Value = body(
            self.http
                .get(format!("{origin}/.well-known/oauth-protected-resource/mcp")),
        )
        .await?;
        let meta: Value = body(
            self.http
                .get(format!("{origin}/.well-known/oauth-authorization-server")),
        )
        .await?;
        let authorize = format!("{origin}/authorize");
        if resource["resource"] != self.resource
            || resource["authorization_servers"] != serde_json::json!([origin])
            || meta["issuer"] != *origin
            || meta["authorization_endpoint"] != authorize
            || meta["token_endpoint"] != format!("{origin}/token")
            || meta["revocation_endpoint"] != format!("{origin}/revoke")
            || !meta["code_challenge_methods_supported"]
                .as_array()
                .is_some_and(|xs| xs.iter().any(|v| v == "S256"))
            || meta["authorization_response_iss_parameter_supported"] != true
        {
            return Err(Error::Discovery);
        }
        Url::parse(&authorize).map_err(|_| Error::Discovery)
    }

    async fn exchange(
        &self,
        vault: &Vault,
        fields: &[(&str, &str)],
        previous: Option<&Saved>,
    ) -> Result<Grant, Error> {
        let mut form = vec![("client_id", CLIENT), ("resource", self.resource.as_str())];
        form.extend_from_slice(fields);
        let start = Instant::now();
        let tokens: Tokens =
            body(self.http.post(format!("{}/token", self.origin)).form(&form)).await?;
        let saved = &tokens.saved;
        if tokens.token_type != "Bearer"
            || tokens.scope != "mcp"
            || !(1..=900).contains(&tokens.expires_in)
            || saved.issuer.is_empty()
            || saved.subject.is_empty()
            || saved.refresh_token.is_empty()
            || tokens.access_token.is_empty()
        {
            return Err(Error::Login);
        }
        if previous.is_some_and(|p| {
            p.subject != saved.subject
                || p.issuer != saved.issuer
                || p.refresh_token == saved.refresh_token
        }) {
            self.revoke(saved).await;
            return Err(Error::Changed);
        }
        if vault.store(Some(saved)).await.is_err() {
            self.revoke(saved).await;
            return Err(Error::Vault);
        }
        Ok(Grant {
            refresh_at: start + Duration::from_secs(tokens.expires_in)
                - Duration::from_millis((tokens.expires_in * 200).min(30000)),
            tokens,
        })
    }

    async fn refresh(&self, vault: &Vault, saved: &Saved) -> Result<Grant, Error> {
        // Remove the single-use grant before sending, including across a restart
        // after a timeout. An uncertain exchange requires a fresh login.
        if vault.0.is_some() {
            let stored = vault.load().await?.ok_or(Error::Changed)?;
            if stored.refresh_token != saved.refresh_token {
                return Err(Error::Changed);
            }
            vault.store(None).await?;
        }
        self.exchange(
            vault,
            &[
                ("grant_type", "refresh_token"),
                ("refresh_token", &saved.refresh_token),
            ],
            Some(saved),
        )
        .await
    }
    async fn revoke(&self, saved: &Saved) {
        let _ = self
            .http
            .post(format!("{}/revoke", self.origin))
            .timeout(Duration::from_secs(4))
            .form(&[("client_id", CLIENT), ("token", &saved.refresh_token)])
            .send()
            .await;
    }

    pub async fn start(&self, interactive: bool) -> Result<Auth, Error> {
        let vault = Vault(self.profile.claim().await?);
        let saved = vault.load().await?;
        if saved.is_none() && !interactive {
            return Err(Error::Login);
        }
        let target = self.discover().await?;
        let grant = if interactive {
            if let Some(old) = saved {
                vault.store(None).await?;
                self.revoke(&old).await;
            }
            let code = browser::login(&self.origin, &self.resource, target).await?;
            self.exchange(
                &vault,
                &[
                    ("grant_type", "authorization_code"),
                    ("redirect_uri", &code.redirect),
                    ("code_verifier", &code.verifier),
                    ("code", &code.value),
                ],
                None,
            )
            .await?
        } else {
            self.refresh(&vault, &saved.ok_or(Error::Login)?).await?
        };
        let scope = Scope {
            gateway: self.resource.clone(),
            issuer: grant.tokens.saved.issuer.clone(),
            subject: grant.tokens.saved.subject.clone(),
            policy_revision: String::new(),
        };
        Ok(Auth {
            vault,
            scope,
            team: self.clone(),
            grant: Arc::new(Mutex::new(Some(grant))),
        })
    }
}
struct Grant {
    tokens: Tokens,
    refresh_at: Instant,
}
#[derive(Clone)]
pub struct Auth {
    vault: Vault,
    pub scope: Scope,
    team: Team,
    grant: Arc<Mutex<Option<Grant>>>,
}
impl Auth {
    pub async fn close(&self) -> Result<(), Error> {
        let mut state = self.grant.lock().await;
        if let Some(grant) = state.take() {
            self.team.revoke(&grant.tokens.saved).await;
            self.vault.store(None).await?;
        }
        Ok(())
    }
    pub async fn access(&self) -> Result<String, Error> {
        let mut state = self.grant.lock().await;
        let current = state.as_ref().ok_or(Error::Login)?;
        if Instant::now() >= current.refresh_at {
            // Consume once. Cancellation or an uncertain response must not replay this grant.
            let old = state.take().ok_or(Error::Login)?;
            *state = Some(self.team.refresh(&self.vault, &old.tokens.saved).await?);
        }
        Ok(state
            .as_ref()
            .ok_or(Error::Login)?
            .tokens
            .access_token
            .clone())
    }
}
