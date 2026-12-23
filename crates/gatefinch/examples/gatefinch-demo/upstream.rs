use crate::Result;
use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, State},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    routing::{get, post},
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    collections::HashMap,
    fs::OpenOptions,
    io::{BufRead, BufReader, Write},
    net::{Ipv4Addr, SocketAddr, TcpStream},
    path::PathBuf,
    sync::{Arc, Mutex},
    time::Duration,
};
use tokio::{net::TcpListener, task::JoinHandle};
use uuid::Uuid;

const SESSION: &str = "mcp-session-id";
type Shared = State<Arc<Service>>;
pub type Server = JoinHandle<std::io::Result<()>>;

pub struct Service {
    kind: &'static str,
    sessions: Mutex<HashMap<String, bool>>,
    pub probes: bool,
    pub events: Option<PathBuf>,
}

impl Service {
    pub fn new(kind: &str) -> Result<Self> {
        let kind = match kind {
            "issues" => "issues",
            "builds" => "builds",
            "extra" => "extra",
            _ => return Err("unknown demo service".into()),
        };
        Ok(Self {
            kind,
            sessions: Mutex::default(),
            probes: false,
            events: None,
        })
    }

    pub async fn listen(self, port: u16) -> Result<(u16, Server)> {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port)).await?;
        let port = listener.local_addr()?.port();
        let app = Router::new()
            .route("/ready", get(health))
            .route("/mcp", post(handle).delete(close))
            .layer(DefaultBodyLimit::max(65536))
            .with_state(Arc::new(self));
        Ok((
            port,
            tokio::spawn(async move { axum::serve(listener, app).await }),
        ))
    }

    fn tools(&self) -> Value {
        let description = match self.kind {
            "issues" => "Get issue details and the related build ID.",
            "builds" => "Get build result and failed step.",
            _ => "Lookup an extra demo record.",
        };
        let mut tools = vec![
            json!({"name":"get","description":description,"inputSchema":{
                "type":"object","properties":{"id":{"type":"string"}},"required":["id"],
                "additionalProperties":false
            }}),
        ];
        if self.probes {
            let probe = |name: String| {
                json!({"name":name,"description":"Synthetic test probe.",
                "inputSchema":{"type":"object","properties":{},"additionalProperties":false}})
            };
            tools.push(probe("slow_write".into()));
            tools.extend((0..60).map(|i| probe(format!("item{i:03}"))));
        }
        json!({"tools":tools})
    }

    async fn call(&self, params: Value) -> std::result::Result<Value, StatusCode> {
        let name = params["name"].as_str().ok_or(StatusCode::BAD_REQUEST)?;
        if let Some(path) = &self.events {
            let entry = json!([self.kind, name]).to_string() + "\n";
            OpenOptions::new()
                .create(true)
                .append(true)
                .open(path)
                .and_then(|mut f| f.write_all(entry.as_bytes()))
                .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;
        }
        let args = &params["arguments"];
        let id = args["id"].as_str();
        let valid = args.as_object().is_some_and(|a| a.len() == 1) && id.is_some();
        let body = match (name, id) {
            ("slow_write", _) if self.probes => {
                // Acknowledge only after the synthetic write has been recorded.
                tokio::time::sleep(Duration::from_millis(1200)).await;
                json!({"stored": true})
            }
            ("get", Some(key)) if self.probes && valid => match key {
                "limited" | "unknown-error" => json!({
                    "error_type": if key == "limited" {"rate_limited"} else {"unrecognized"},
                    "message":"private-marker"
                }),
                "forbidden" => json!({"error":{"code":"permission_denied"}}),
                "text-only" => {
                    return Ok(json!({"isError":true, "content":[
                    {"type":"text","text":"rate_limited private-marker"}]}));
                }
                _ => self.lookup(key),
            },
            ("get", Some(key)) if valid => self.lookup(key),
            _ => json!({"error_type":"invalid_arguments"}),
        };
        Ok(
            json!({"isError":body.get("error_type").is_some() || body.get("error").is_some(),
            "structuredContent":body, "content":[{"type":"text","text":body.to_string()}]}),
        )
    }

    fn lookup(&self, key: &str) -> Value {
        match (self.kind, key) {
            ("issues", "OPS-42") => {
                json!({"id":key,"build":"B-17","title":"Investigate a failed build"})
            }
            ("builds", "B-17") => json!({"id":key,"status":"failed","step":"unit-tests",
                "summary":"test_cart_total expected 42, got 41"}),
            ("extra", _) => json!({"id":"extra"}),
            _ => json!({"error_type":"not_found"}),
        }
    }
}

#[derive(Deserialize)]
struct Request {
    method: String,
    id: Option<Value>,
    #[serde(default)]
    params: Value,
}

async fn handle(State(service): Shared, headers: HeaderMap, Json(req): Json<Request>) -> Response {
    let (sid, result) = if req.method == "initialize" {
        let sid = Uuid::new_v4().simple().to_string();
        service.sessions.lock().unwrap().insert(sid.clone(), false);
        (
            sid,
            json!({"protocolVersion":"2025-06-18","capabilities":{"tools":{}},
            "serverInfo":{"name":service.kind,"version":env!("CARGO_PKG_VERSION")}}),
        )
    } else {
        let Some(sid) = session(&headers) else {
            return StatusCode::NOT_FOUND.into_response();
        };
        {
            let mut sessions = service.sessions.lock().unwrap();
            let Some(discovered) = sessions.get_mut(sid) else {
                return StatusCode::NOT_FOUND.into_response();
            };
            if req.id.is_none() {
                return StatusCode::ACCEPTED.into_response();
            }
            if req.method == "tools/list" {
                *discovered = true;
            }
        }
        let result = match req.method.as_str() {
            "tools/list" => service.tools(),
            "tools/call" => match service.call(req.params).await {
                Ok(result) => result,
                Err(status) => return status.into_response(),
            },
            _ => return StatusCode::BAD_REQUEST.into_response(),
        };
        (sid.to_string(), result)
    };
    (
        [(SESSION, sid)],
        Json(json!({"jsonrpc":"2.0","id":req.id,"result":result})),
    )
        .into_response()
}

fn session(headers: &HeaderMap) -> Option<&str> {
    headers.get(SESSION)?.to_str().ok()
}

async fn close(State(service): Shared, headers: HeaderMap) -> StatusCode {
    if let Some(id) = session(&headers) {
        service.sessions.lock().unwrap().remove(id);
    }
    StatusCode::NO_CONTENT
}

async fn health(State(service): Shared) -> StatusCode {
    if service
        .sessions
        .lock()
        .unwrap()
        .values()
        .any(|discovered| *discovered)
    {
        StatusCode::NO_CONTENT
    } else {
        StatusCode::SERVICE_UNAVAILABLE
    }
}

pub fn ready(port: u16) -> Result {
    let addr = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let timeout = Duration::from_secs(1);
    let mut conn = TcpStream::connect_timeout(&addr, timeout)?;
    conn.set_read_timeout(Some(timeout))?;
    conn.set_write_timeout(Some(timeout))?;
    conn.write_all(b"GET /ready HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")?;
    let mut status = String::new();
    BufReader::with_capacity(128, conn).read_line(&mut status)?;
    if status.split_whitespace().nth(1) != Some("204") {
        return Err("waiting for gateway discovery".into());
    }
    Ok(())
}
