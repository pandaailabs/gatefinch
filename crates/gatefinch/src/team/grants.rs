//! All transitions happen under a short, synchronous lock. No network waits here.
use super::{HttpService, challenge, provider::Transaction, random};
use crate::handler::Gateway;
use gatefinch::identity::Team;
use gatefinch_core::runtime::Principal;
use rmcp::transport::streamable_http_server::StreamableHttpServerConfig;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    collections::{HashMap, HashSet},
    time::Duration,
};
use tokio::time::Instant;
use tokio_util::sync::CancellationToken;

const CAPACITY: usize = 2048;
const MAX_SESSION: Duration = Duration::from_secs(8 * 3600);

#[derive(Deserialize)]
pub struct Authorize {
    pub client_id: String,
    pub redirect_uri: String,
    pub state: String,
    pub response_type: String,
    pub resource: String,
    pub code_challenge: String,
    pub code_challenge_method: String,
    pub scope: Option<String>,
}
#[derive(Deserialize)]
pub struct Exchange {
    pub grant_type: String,
    pub client_id: String,
    pub resource: String,
    pub code: Option<String>,
    pub redirect_uri: Option<String>,
    pub code_verifier: Option<String>,
    pub refresh_token: Option<String>,
    pub scope: Option<String>,
}
pub struct Pending {
    pub client: Authorize,
    pub oidc: Transaction,
    pub browser: String,
}
struct Code {
    owner: Principal,
    client: Authorize,
}
struct Lease {
    owner: Principal,
    client_id: String,
    service: HttpService,
    cancel: CancellationToken,
    expires: Instant,
    access_expires: Instant,
    access: String,
    refresh: String,
    retired: HashSet<String>,
}
impl Drop for Lease {
    fn drop(&mut self) {
        self.cancel.cancel();
    }
}
impl Lease {
    fn issue(&mut self, config: &Team) -> Value {
        let access = random();
        let refresh = random();
        self.access = challenge(&access);
        self.refresh = challenge(&refresh);
        let ttl = config.access_seconds.min(
            self.expires
                .saturating_duration_since(Instant::now())
                .as_secs(),
        );
        self.access_expires = Instant::now() + Duration::from_secs(ttl);
        json!({"access_token":access,"token_type":"Bearer","refresh_token":refresh,
            "expires_in":ttl,"scope":"mcp","subject":self.owner.subject,"issuer":self.owner.issuer})
    }
}

#[derive(Default)]
pub struct Store {
    pending: HashMap<String, (Instant, Pending)>,
    codes: HashMap<String, (Instant, Code)>,
    // Index by digest so every MCP request needs a single lookup.
    sessions: HashMap<String, Lease>,
}
impl Store {
    pub fn prune(&mut self) {
        let now = Instant::now();
        self.pending.retain(|_, (end, _)| *end > now);
        self.codes.retain(|_, (end, _)| *end > now);
        self.sessions.retain(|_, s| s.expires > now);
    }
    pub fn begin(&mut self, value: Pending) -> bool {
        self.prune();
        if self.pending.len() >= CAPACITY {
            return false;
        }
        self.pending.insert(
            value.oidc.state.clone(),
            (Instant::now() + Duration::from_secs(300), value),
        );
        true
    }
    pub fn take(&mut self, state: &str, browser: &str) -> Option<Pending> {
        let (end, value) = self.pending.get(state)?;
        if *end <= Instant::now() || value.browser != browser {
            return None;
        }
        self.pending.remove(state).map(|(_, p)| p)
    }
    pub fn authorize(&mut self, client: Authorize, owner: Principal) -> Option<String> {
        self.prune();
        if self.codes.len() >= CAPACITY {
            return None;
        }
        let code = random();
        self.codes.insert(
            challenge(&code),
            (
                Instant::now() + Duration::from_secs(60),
                Code { client, owner },
            ),
        );
        Some(code)
    }
    pub fn exchange(
        &mut self,
        request: Exchange,
        config: &Team,
        gateway: &Gateway,
    ) -> Option<Value> {
        self.prune();
        if request.resource != format!("{}/mcp", config.public_origin)
            || request.scope.is_some_and(|s| s != "mcp")
        {
            return None;
        }
        match request.grant_type.as_str() {
            "authorization_code" => {
                let (_, code) = self.codes.remove(&challenge(request.code.as_ref()?))?;
                let verifier = request.code_verifier?;
                if request.client_id != code.client.client_id
                    || request.redirect_uri? != code.client.redirect_uri
                    || !(43..=128).contains(&verifier.len())
                    || !verifier
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || b"-._~".contains(&c))
                    || challenge(&verifier) != code.client.code_challenge
                    || self.sessions.len() >= CAPACITY
                {
                    return None;
                }
                let gateway = gateway.clone();
                let principal = code.owner.clone();
                let cancel = CancellationToken::new();
                let host = config.public_origin.strip_prefix("https://")?;
                let service = HttpService::new(
                    move || Ok(gateway.bind(principal.clone())),
                    Default::default(),
                    StreamableHttpServerConfig::default()
                        .with_allowed_hosts([host])
                        .with_allowed_origins([config.public_origin.clone()])
                        .with_cancellation_token(cancel.clone()),
                );
                let now = Instant::now();
                let mut lease = Lease {
                    owner: code.owner,
                    client_id: request.client_id,
                    service,
                    cancel,
                    expires: now + MAX_SESSION,
                    access_expires: now,
                    access: String::new(),
                    refresh: String::new(),
                    retired: HashSet::new(),
                };
                let result = lease.issue(config);
                self.sessions.insert(lease.access.clone(), lease);
                Some(result)
            }
            "refresh_token" => {
                let hash = challenge(request.refresh_token.as_ref()?);
                let key = self.sessions.iter().find_map(|(k, lease)| {
                    (lease.client_id == request.client_id
                        && (lease.refresh == hash || lease.retired.contains(&hash)))
                    .then(|| k.clone())
                })?;
                // Remove the old key before issuing its replacement. Reuse cancels this grant.
                let mut lease = self.sessions.remove(&key)?;
                if lease.refresh != hash
                    || lease.retired.len() >= 2048
                    || lease.expires <= Instant::now() + Duration::from_secs(1)
                {
                    return None;
                }
                lease.retired.insert(hash);
                let result = lease.issue(config);
                self.sessions.insert(lease.access.clone(), lease);
                Some(result)
            }
            _ => None,
        }
    }
    pub fn revoke(&mut self, token: &str, client_id: &str) {
        let hash = challenge(token);
        self.sessions.retain(|_, s| {
            s.client_id != client_id
                || (s.access != hash && s.refresh != hash && !s.retired.contains(&hash))
        });
    }
    pub fn service(&self, token: &str) -> Option<HttpService> {
        let hash = challenge(token);
        let now = Instant::now();
        self.sessions
            .get(&hash)
            .filter(|s| s.expires > now && s.access_expires > now)
            .map(|s| s.service.clone())
    }
}
