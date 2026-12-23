//! Independent, bounded MCP discovery. Only published sources start a worker.
use crate::common::*;
use async_trait::async_trait;
use gatefinch_core::{
    dispatch::TransportFailure,
    runtime::{Backend, valid_name},
};
use rmcp::{
    RoleClient, ServiceExt,
    model::{CallToolRequestParams, CallToolResult, JsonObject, PaginatedRequestParams, Tool},
    service::RunningService,
    transport::streamable_http_client::{
        StreamableHttpClientTransport, StreamableHttpClientTransportConfig,
    },
};
use std::{
    collections::BTreeSet,
    sync::{Arc, RwLock},
    time::Duration,
};
use tokio::{
    sync::watch,
    time::{sleep, timeout_at},
};

type Session = RunningService<RoleClient, ()>;
struct Directory {
    session: Arc<Session>,
    tools: Vec<Tool>,
}
pub struct Remote {
    http: reqwest::Client,
    config: StreamableHttpClientTransportConfig,
    allowed: BTreeSet<String>,
    current: RwLock<Option<Directory>>,
}
impl Remote {
    pub fn new(
        raw: &str,
        bearer: Option<String>,
        allowed: BTreeSet<String>,
    ) -> Result<Self, ConfigError> {
        let url = parse_url(raw, &["http", "https"])?;
        if !url.username().is_empty()
            || url.password().is_some()
            || (url.scheme() == "http" && !local(&url))
        {
            return Err("use HTTPS or loopback HTTP without inline credentials");
        }
        let http = endpoint_client(&url)
            .build()
            .map_err(|_| "cannot initialize HTTP client")?;
        let mut config = StreamableHttpClientTransportConfig::with_uri(raw.to_owned());
        config.reinit_on_expired_session = false;
        config.allow_stateless = true;
        config.auth_header = bearer;
        Ok(Self {
            http,
            config,
            allowed,
            current: RwLock::new(None),
        })
    }

    async fn discover(&self, deadline: tokio::time::Instant) -> Option<Directory> {
        let active = self
            .current
            .read()
            .ok()?
            .as_ref()
            .map(|d| d.session.clone());
        let session = match active.filter(|s| !s.is_closed()) {
            Some(session) => session,
            None => {
                let transport = StreamableHttpClientTransport::with_client(
                    gatefinch_http_client::BoundClient::new(self.http.clone()),
                    self.config.clone(),
                );
                Arc::new(().serve(transport).await.ok()?)
            }
        };
        let mut cursor = None;
        let mut names = BTreeSet::new();
        let mut tools = vec![];
        for _ in 0..32 {
            let page = gatefinch_http_client::list_tools(
                &session,
                cursor.map(|c| PaginatedRequestParams::default().with_cursor(Some(c))),
                deadline,
            )
            .await
            .ok()?;
            for tool in page.tools {
                if !valid_name(&tool.name) || !names.insert(tool.name.clone()) || names.len() > 2048
                {
                    return None;
                }
                if self.allowed.contains(tool.name.as_ref()) {
                    tools.push(tool);
                }
            }
            cursor = page.next_cursor;
            if cursor.is_none() {
                return (!tools.is_empty()).then_some(Directory { session, tools });
            }
        }
        None
    }

    pub fn start(self: &Arc<Self>, changes: watch::Sender<u64>) {
        let weak = Arc::downgrade(self);
        tokio::spawn(async move {
            while let Some(source) = weak.upgrade() {
                let deadline = tokio::time::Instant::now() + Duration::from_secs(5);
                let result = timeout_at(deadline, source.discover(deadline))
                    .await
                    .ok()
                    .flatten();
                let offline = result.is_none();
                let changed = {
                    let mut directory = source.current.write().unwrap();
                    let changed =
                        directory.as_ref().map(|d| &d.tools) != result.as_ref().map(|d| &d.tools);
                    *directory = result;
                    changed
                };
                drop(source);
                if changed {
                    changes.send_modify(|n| *n += 1);
                }
                sleep(Duration::from_secs(if offline { 3 } else { 15 })).await;
            }
        });
    }
}
#[async_trait]
impl Backend for Remote {
    fn exposes(&self, name: &str) -> bool {
        self.current
            .read()
            .unwrap()
            .as_ref()
            .is_some_and(|d| d.tools.iter().any(|t| t.name == name))
    }
    fn tools(&self) -> Vec<Tool> {
        self.current
            .read()
            .unwrap()
            .as_ref()
            .map(|d| d.tools.clone())
            .unwrap_or_default()
    }
    async fn call(
        &self,
        name: &str,
        args: JsonObject,
        deadline: tokio::time::Instant,
    ) -> Result<CallToolResult, TransportFailure> {
        let session = self
            .current
            .read()
            .unwrap()
            .as_ref()
            .filter(|d| d.tools.iter().any(|t| t.name == name))
            .map(|d| d.session.clone());
        let Some(session) = session else {
            return Ok(error("unavailable"));
        };
        gatefinch_http_client::call_tool(
            &session,
            CallToolRequestParams::new(name.to_owned()).with_arguments(args),
            deadline,
        )
        .await
        .map_err(|_| TransportFailure)
    }
}
