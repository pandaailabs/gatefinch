//! Confidential OIDC client. No provider token is exposed to MCP clients.
use super::{challenge, random};
use gatefinch::identity::{Team, https};
use gatefinch_core::runtime::Principal;
use jsonwebtoken::{
    Algorithm, DecodingKey, Validation, decode, decode_header, get_current_timestamp,
    jwk::{Jwk, KeyAlgorithm, KeyOperations, PublicKeyUse},
};
use reqwest::Client;
use serde::{Deserialize, de::DeserializeOwned};
use std::time::Duration;
use url::Url;

#[derive(Deserialize)]
struct Discovery {
    issuer: String,
    authorization_endpoint: String,
    token_endpoint: String,
    jwks_uri: String,
}
#[derive(Deserialize)]
struct TokenResponse {
    id_token: String,
}
#[derive(Deserialize)]
struct Claims {
    sub: String,
    iat: u64,
    exp: u64,
    nonce: String,
    azp: Option<String>,
    aud: serde_json::Value,
    hd: Option<String>,
    tid: Option<String>,
}
#[derive(Deserialize)]
struct Keys {
    keys: Vec<serde_json::Value>,
}

pub(super) enum LoginError {
    Denied,
    Unavailable,
}

async fn receive<T: DeserializeOwned>(request: reqwest::RequestBuilder) -> Result<T, LoginError> {
    let mut response = request.send().await.map_err(|_| LoginError::Unavailable)?;
    if !response.status().is_success() {
        return Err(match response.status().as_u16() {
            400 | 401 | 403 => LoginError::Denied,
            _ => LoginError::Unavailable,
        });
    }
    let mut body = Vec::new();
    while let Some(chunk) = response
        .chunk()
        .await
        .map_err(|_| LoginError::Unavailable)?
    {
        if body.len() + chunk.len() > 512 * 1024 {
            return Err(LoginError::Unavailable);
        }
        body.extend_from_slice(&chunk);
    }
    serde_json::from_slice(&body).map_err(|_| LoginError::Unavailable)
}

pub struct IdentityProvider {
    token_client: Client,
    keys_client: Client,
    endpoints: Discovery,
    secret: String,
    callback: String,
    authorization: Url,
}

pub struct Transaction {
    pub state: String,
    nonce: String,
    verifier: String,
}
impl IdentityProvider {
    pub async fn discover(config: &Team) -> Result<Self, &'static str> {
        let root = if let Some(file) = &config.ca_file {
            let pem = tokio::fs::read(file)
                .await
                .map_err(|_| "cannot read OIDC root CA")?;
            Some(reqwest::Certificate::from_pem(&pem).map_err(|_| "invalid OIDC root CA")?)
        } else {
            None
        };
        let build = |url: &Url| {
            let mut http = gatefinch::endpoint_client(url)
                .https_only(true)
                .timeout(Duration::from_secs(8));
            if let Some(cert) = &root {
                http = http.add_root_certificate(cert.clone());
            }
            http.build()
                .map_err(|_| "failed to initialize OIDC TLS client")
        };
        let issuer = config.oidc.issuer();
        let origin = https(&issuer)?;
        let client = build(&origin)?;
        let endpoints: Discovery =
            receive(client.get(format!("{issuer}/.well-known/openid-configuration")))
                .await
                .map_err(|_| "OIDC Discovery failed")?;
        if endpoints.issuer != issuer {
            return Err("OIDC issuer mismatch");
        }
        // Discovery can point at other hosts. Decide proxy routing for each
        // endpoint independently, sharing the issuer pool on the same origin.
        let for_endpoint = |raw: &str| {
            let url = https(raw)?;
            if url.origin() == origin.origin() {
                Ok(client.clone())
            } else {
                build(&url)
            }
        };
        let token_client = for_endpoint(&endpoints.token_endpoint)?;
        let keys_client = for_endpoint(&endpoints.jwks_uri)?;
        let authorization = https(&endpoints.authorization_endpoint)?;
        let secret =
            std::env::var(&config.client_secret_env).map_err(|_| "missing OIDC credential")?;
        let callback = format!("{}/oidc/callback", config.public_origin);
        Ok(Self {
            token_client,
            keys_client,
            endpoints,
            secret,
            callback,
            authorization,
        })
    }

    pub fn start(&self, config: &Team) -> (Transaction, Url) {
        let tx = Transaction {
            state: random(),
            nonce: random(),
            verifier: random(),
        };
        let mut redirect = self.authorization.clone();
        redirect.query_pairs_mut().extend_pairs([
            ("response_type", "code"),
            ("scope", "openid email"),
            ("client_id", &config.client_id),
            ("redirect_uri", &self.callback),
            ("state", &tx.state),
            ("nonce", &tx.nonce),
            ("code_challenge_method", "S256"),
            ("code_challenge", &challenge(&tx.verifier)),
            ("prompt", "select_account"),
        ]);
        (tx, redirect)
    }

    pub async fn finish(
        &self,
        config: &Team,
        tx: Transaction,
        code: &str,
    ) -> Result<Principal, LoginError> {
        let token: TokenResponse = receive(
            self.token_client
                .post(&self.endpoints.token_endpoint)
                .form(&[
                    ("grant_type", "authorization_code"),
                    ("client_id", &config.client_id),
                    ("client_secret", &self.secret),
                    ("redirect_uri", &self.callback),
                    ("code", code),
                    ("code_verifier", &tx.verifier),
                ]),
        )
        .await?;
        let header = decode_header(&token.id_token).map_err(|_| LoginError::Denied)?;
        if header.alg != Algorithm::RS256 {
            return Err(LoginError::Denied);
        }
        let kid = header
            .kid
            .filter(|s| !s.is_empty())
            .ok_or(LoginError::Denied)?;
        let keys: Keys = receive(self.keys_client.get(&self.endpoints.jwks_uri)).await?;
        let mut matching = keys
            .keys
            .into_iter()
            .filter(|k| k["kid"] == kid && k["kty"] == "RSA");
        let jwk: Jwk = serde_json::from_value(matching.next().ok_or(LoginError::Denied)?)
            .map_err(|_| LoginError::Denied)?;
        if matching.next().is_some()
            || !matches!(jwk.common.key_algorithm, None | Some(KeyAlgorithm::RS256))
            || !matches!(
                jwk.common.public_key_use,
                None | Some(PublicKeyUse::Signature)
            )
            || jwk
                .common
                .key_operations
                .as_ref()
                .is_some_and(|ops| !ops.contains(&KeyOperations::Verify))
        {
            return Err(LoginError::Denied);
        }
        let key = DecodingKey::from_jwk(&jwk).map_err(|_| LoginError::Denied)?;
        let mut checks = Validation::new(Algorithm::RS256);
        checks.set_required_spec_claims(&["iss", "sub", "aud", "exp"]);
        checks.set_issuer(&[&self.endpoints.issuer]);
        checks.set_audience(&[&config.client_id]);
        checks.leeway = 0;
        checks.validate_nbf = true;
        let c = decode::<Claims>(&token.id_token, &key, &checks)
            .map_err(|_| LoginError::Denied)?
            .claims;
        let now = get_current_timestamp();
        if c.sub.trim().is_empty()
            || c.sub.len() > 255
            || c.nonce != tx.nonce
            || c.iat > now + 30
            || c.exp <= now
            || c.exp <= c.iat
            || !(c.aud == config.client_id || c.aud == serde_json::json!([config.client_id]))
            || c.azp.is_some_and(|id| id != config.client_id)
            || !config.oidc.admits(c.hd.as_deref(), c.tid.as_deref())
        {
            return Err(LoginError::Denied);
        }
        Ok(Principal {
            issuer: self.endpoints.issuer.clone(),
            subject: c.sub,
        })
    }
}

#[cfg(test)]
mod claims_test;
