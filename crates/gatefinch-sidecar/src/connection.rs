//! A login owns its session, directory and invalidation counter. Nothing is shared across users.
use gatefinch_core::catalog::{Catalog, DiscoveryError, Scope};
use rmcp::{
    ClientHandler, RoleClient, ServiceExt,
    model::{CallToolRequestParams, CallToolResult, JsonObject, PaginatedRequestParams, Tool},
    service::{NotificationContext, RunningService},
    transport::streamable_http_client::{
        StreamableHttpClientTransport, StreamableHttpClientTransportConfig,
    },
};
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    path::Path,
    sync::{
        Arc,
        atomic::{AtomicU64, Ordering},
    },
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use tokio::time::{Instant, timeout};

pub type Response = CallToolResult;
pub fn failure(code: &str, next: &str, unknown: bool) -> Response {
    Response::structured_error(
        json!({"error_type":code,"next_action":next,"outcome_unknown":unknown,"auto_retry":false}),
    )
}
pub fn invalid() -> Response {
    failure("invalid_arguments", "inspect_input_schema", false)
}

struct Updates(Arc<AtomicU64>);
impl ClientHandler for Updates {
    async fn on_tool_list_changed(&self, _: NotificationContext<RoleClient>) {
        self.0.fetch_add(1, Ordering::SeqCst);
    }
}

pub struct Connection {
    pub auth: Option<crate::team::Auth>,
    session: RunningService<RoleClient, Updates>,
    scope: Scope,
    cache: Catalog,
    epoch: Arc<AtomicU64>,
    refreshed: AtomicU64,
    revision: AtomicU64,
    pages: AtomicU64,
    bytes: AtomicU64,
}
impl Connection {
    pub async fn demo(dir: &Path, interactive: bool) -> Result<Self, Response> {
        let config_error = || {
            failure(
                "demo_profile_unavailable",
                "check_local_demo_directory",
                false,
            )
        };
        let endpoint = tokio::fs::read_to_string(dir.join("endpoint"))
            .await
            .map_err(|_| config_error())?;
        let addr = endpoint
            .strip_prefix("http://127.0.0.1:")
            .and_then(|s| s.strip_suffix("/mcp"))
            .and_then(|s| s.parse::<u16>().ok())
            .filter(|n| *n > 0)
            .ok_or_else(config_error)?;
        let subject = match tokio::fs::read_to_string(dir.join("account")).await {
            Ok(value) if matches!(value.trim(), "guest" | "developer") => value.trim().to_owned(),
            // Only an explicit login may select the guest fallback. Directory
            // discovery requires a valid, locally selected demo account.
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                if !interactive {
                    return Err(failure("login_required", "open_login", false));
                }
                "guest".into()
            }
            _ => return Err(config_error()),
        };
        let token = tokio::fs::read_to_string(dir.join(format!("{subject}.token")))
            .await
            .map_err(|_| config_error())?;
        if token.len() != 64 || !token.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(config_error());
        }
        let scope = Scope {
            gateway: format!("http://127.0.0.1:{addr}/mcp"),
            issuer: "demo".into(),
            subject,
            policy_revision: String::new(),
        };
        Self::connect(scope, token).await
    }

    pub async fn connect(scope: Scope, token: String) -> Result<Self, Response> {
        let network = || failure("gateway_unavailable", "check_gateway_connection", false);
        let http = reqwest::Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .connect_timeout(Duration::from_secs(3))
            .build()
            .map_err(|_| network())?;
        let mut config =
            StreamableHttpClientTransportConfig::with_uri(scope.gateway.clone()).auth_header(token);
        config.reinit_on_expired_session = false;
        Self::open(scope, http, config, None).await
    }

    pub async fn team(auth: crate::team::Auth) -> Result<Self, Response> {
        let mut config = StreamableHttpClientTransportConfig::with_uri(auth.scope.gateway.clone());
        config.reinit_on_expired_session = false;
        Self::open(auth.scope.clone(), auth.clone(), config, Some(auth)).await
    }
    async fn open<C: rmcp::transport::streamable_http_client::StreamableHttpClient + Sync>(
        scope: Scope,
        http: C,
        config: StreamableHttpClientTransportConfig,
        auth: Option<crate::team::Auth>,
    ) -> Result<Self, Response> {
        let network = || failure("gateway_unavailable", "check_gateway_connection", false);
        let transport = StreamableHttpClientTransport::with_client(
            gatefinch_http_client::BoundClient::new(http),
            config,
        );
        let epoch = Arc::new(AtomicU64::new(0));
        let session = timeout(
            Duration::from_secs(6),
            Updates(epoch.clone()).serve(transport),
        )
        .await
        .map_err(|_| network())?
        .map_err(|_| failure("initialize_failed", "check_login_and_protocol", false))?;
        Ok(Self {
            auth,
            scope,
            session,
            epoch,
            cache: Catalog::default(),
            refreshed: 0.into(),
            revision: 0.into(),
            pages: 0.into(),
            bytes: 0.into(),
        })
    }

    pub fn status(&self) -> Value {
        let refreshed = self.refreshed.load(Ordering::Relaxed);
        json!({"logged_in":!self.session.is_closed(),"subject":self.scope.subject,"issuer":self.scope.issuer,
            "directory_revision":(refreshed>0).then(||self.revision.load(Ordering::Relaxed)),
            "refreshed_unix_ms":(refreshed>0).then_some(refreshed),
            "directory_pages":self.pages.load(Ordering::Relaxed),"directory_json_bytes":self.bytes.load(Ordering::Relaxed)})
    }

    async fn fetch(&self, deadline: Instant) -> Result<Vec<Tool>, DiscoveryError> {
        let mut tools = vec![];
        let mut cursor = None;
        let mut names = BTreeSet::new();
        let mut revision = None;
        for _ in 0..128 {
            let page = gatefinch_http_client::list_tools(
                &self.session,
                cursor.map(|c| PaginatedRequestParams::default().with_cursor(Some(c))),
                deadline,
            )
            .await
            .map_err(|_| DiscoveryError::Unavailable)?;
            self.pages.fetch_add(1, Ordering::Relaxed);
            self.bytes.fetch_add(
                serde_json::to_vec(&page)
                    .map_err(|_| DiscoveryError::Unavailable)?
                    .len() as u64,
                Ordering::Relaxed,
            );
            let version = page
                .meta
                .and_then(|m| m.0.get("gatefinch/revision")?.as_u64())
                .ok_or(DiscoveryError::Unavailable)?;
            if revision.is_some_and(|old| old != version) {
                return Err(DiscoveryError::Unavailable);
            }
            revision = Some(version);
            for t in page.tools {
                if !names.insert(t.name.clone()) || names.len() > 6400 {
                    return Err(DiscoveryError::Unavailable);
                }
                tools.push(t);
            }
            cursor = page.next_cursor;
            if cursor.is_none() {
                self.revision.store(version, Ordering::Relaxed);
                self.refreshed.store(
                    SystemTime::now()
                        .duration_since(UNIX_EPOCH)
                        .unwrap_or_default()
                        .as_millis() as u64,
                    Ordering::Relaxed,
                );
                return Ok(tools);
            }
        }
        Err(DiscoveryError::Unavailable)
    }

    pub async fn list(&self, force: bool) -> Result<Arc<[Tool]>, Response> {
        let unavailable = || failure("catalog_unavailable", "check_gateway_or_open_login", false);
        if self.session.is_closed() {
            return Err(unavailable());
        }
        if force {
            self.epoch.fetch_add(1, Ordering::SeqCst);
        }
        let deadline = Instant::now() + Duration::from_secs(8);
        for _ in 0..2 {
            let epoch = self.epoch.load(Ordering::SeqCst);
            let mut scope = self.scope.clone();
            scope.policy_revision = epoch.to_string();
            let result = self
                .cache
                .list(&scope, deadline, || self.fetch(deadline))
                .await;
            if self.epoch.load(Ordering::SeqCst) != epoch {
                continue;
            }
            return match result {
                Ok(tools) => Ok(tools),
                Err(DiscoveryError::Empty) => Ok(Arc::from([])),
                Err(_) => Err(unavailable()),
            };
        }
        Err(unavailable())
    }

    pub async fn run(&self, name: String, args: JsonObject) -> Response {
        let request = CallToolRequestParams::new(name).with_arguments(args);
        let deadline = Instant::now() + Duration::from_secs(125);
        match tokio::time::timeout_at(
            deadline,
            gatefinch_http_client::call_tool(&self.session, request, deadline),
        )
        .await
        {
            Ok(Ok(result)) => {
                // A bad argument does not invalidate a healthy directory.
                if result.is_error == Some(true)
                    && result
                        .structured_content
                        .as_ref()
                        .and_then(|v| v.get("error_type"))
                        .and_then(Value::as_str)
                        == Some("denied")
                {
                    self.epoch.fetch_add(1, Ordering::SeqCst);
                }
                result
            }
            _ => failure("gateway_transport", "verify_outcome_before_retry", true),
        }
    }
}
