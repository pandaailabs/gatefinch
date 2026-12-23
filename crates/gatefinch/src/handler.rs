//! One handler for stdio and HTTP. Identity is bound at the trusted ingress.

use gatefinch_core::{
    dispatch::Audit,
    runtime::{Principal, Runtime},
};
use rmcp::{
    ErrorData, RoleServer, ServerHandler,
    model::{
        CallToolRequestParams, CallToolResult, ListToolsResult, PaginatedRequestParams,
        ServerCapabilities, ServerInfo,
    },
    service::{NotificationContext, RequestContext},
};
use std::{
    io::Write,
    sync::{
        Arc,
        atomic::{AtomicU64, Ordering},
        mpsc,
    },
    time::Duration,
};
use tokio::{sync::watch, time::Instant};

#[derive(Clone)]
pub struct Gateway {
    changes: watch::Receiver<u64>,
    audit: mpsc::SyncSender<(u64, Principal, String, Audit)>,
    dropped: Arc<AtomicU64>,
    runtime: Arc<Runtime>,
}

impl Gateway {
    pub fn new(runtime: Arc<Runtime>, changes: watch::Receiver<u64>) -> Self {
        let (audit, rx) = mpsc::sync_channel::<(u64, Principal, String, Audit)>(256);
        let dropped = Arc::new(AtomicU64::new(0));
        let count = dropped.clone();
        // A blocked stderr must not occupy an asynchronous worker.
        std::thread::spawn(move || {
            while let Ok((revision, owner, tool, event)) = rx.recv() {
                let dropped = count.swap(0, Ordering::Relaxed);
                let entry = serde_json::json!({"revision":revision,"tool":tool,
                    "principal":owner.subject,"issuer":owner.issuer,"event":event,"dropped":dropped});
                if writeln!(std::io::stderr(), "{entry}").is_err() {
                    count.fetch_add(dropped.saturating_add(1), Ordering::Relaxed);
                }
            }
        });
        Self {
            runtime,
            changes,
            audit,
            dropped,
        }
    }
    pub fn bind(&self, principal: Principal) -> Session {
        Session {
            gateway: self.clone(),
            principal,
        }
    }
}

pub struct Session {
    gateway: Gateway,
    principal: Principal,
}

impl ServerHandler for Session {
    async fn on_initialized(&self, context: NotificationContext<RoleServer>) {
        let mut changes = self.gateway.changes.clone();
        changes.borrow_and_update();
        tokio::spawn(async move {
            loop {
                tokio::select! {
                    event=changes.changed()=>{
                        if event.is_err() || context.peer.notify_tool_list_changed().await.is_err(){break;}
                    }
                    _=tokio::time::sleep(Duration::from_secs(30))=>{
                        if context.peer.is_transport_closed(){break;}
                    }
                }
            }
        });
    }

    fn get_info(&self) -> ServerInfo {
        ServerInfo::new(
            ServerCapabilities::builder()
                .enable_tools()
                .enable_tool_list_changed()
                .build(),
        )
    }
    async fn list_tools(
        &self,
        params: Option<PaginatedRequestParams>,
        _: RequestContext<RoleServer>,
    ) -> Result<ListToolsResult, ErrorData> {
        const PAGE: usize = 50;
        let revision = *self.gateway.changes.borrow();
        let start = match params.and_then(|p| p.cursor) {
            None => 0,
            Some(cursor) => cursor
                .split_once('.')
                .filter(|(v, _)| v.parse::<u64>().ok() == Some(revision))
                .and_then(|(_, offset)| offset.parse::<usize>().ok())
                .filter(|i| *i > 0 && i.is_multiple_of(PAGE))
                .ok_or_else(|| ErrorData::invalid_params("restart directory listing", None))?,
        };
        let mut tools = self.gateway.runtime.list(&self.principal);
        if start > tools.len() || *self.gateway.changes.borrow() != revision {
            return Err(ErrorData::invalid_params("restart directory listing", None));
        }
        tools.sort_by(|a, b| a.name.cmp(&b.name));
        let next_cursor =
            (tools.len() - start > PAGE).then(|| format!("{revision}.{}", start + PAGE));
        let mut page =
            ListToolsResult::with_all_items(tools.into_iter().skip(start).take(PAGE).collect());
        page.next_cursor = next_cursor;
        page.meta
            .get_or_insert_with(Default::default)
            .0
            .insert("gatefinch/revision".into(), revision.into());
        Ok(page)
    }
    async fn call_tool(
        &self,
        request: CallToolRequestParams,
        context: RequestContext<RoleServer>,
    ) -> Result<CallToolResult, ErrorData> {
        let (revision, mut out) = self
            .gateway
            .runtime
            .call_cancellable(
                &self.principal,
                &request.name,
                request.arguments.unwrap_or_default(),
                Instant::now() + Duration::from_secs(120),
                context.ct.cancelled(),
            )
            .await;
        out.result
            .meta
            .get_or_insert_with(Default::default)
            .0
            .insert(
                "gatefinch/requestId".into(),
                out.audit.request_id.to_string().into(),
            );
        let name = if out.audit.attempts == 0
            && !self.gateway.runtime.known_tool(revision, &request.name)
        {
            "<not-sent>".to_owned()
        } else {
            request.name.into_owned()
        };
        if self
            .gateway
            .audit
            .try_send((revision, self.principal.clone(), name, out.audit))
            .is_err()
        {
            self.gateway.dropped.fetch_add(1, Ordering::Relaxed);
        }
        Ok(out.result)
    }
}
