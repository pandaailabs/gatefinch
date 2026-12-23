//! Loopback only. Each demonstration identity owns a separate session manager.
use crate::{
    handler::Gateway,
    http_service::{self, HttpService},
};
use axum::{
    Router,
    extract::{Request, State},
    http::{StatusCode, header},
    response::{IntoResponse, Response},
    routing::any,
};
use gatefinch_core::runtime::Principal;
use rmcp::transport::streamable_http_server::StreamableHttpServerConfig;
use std::{path::Path, sync::Arc};
use uuid::Uuid;

struct Account {
    authorization: String,
    service: HttpService,
}

async fn route(State(accounts): State<Arc<Vec<Account>>>, mut request: Request) -> Response {
    let headers = request.headers();
    if headers.contains_key(header::ORIGIN) || headers.get_all("mcp-session-id").iter().count() > 1
    {
        return StatusCode::FORBIDDEN.into_response();
    }
    let mut values = headers.get_all(header::AUTHORIZATION).iter();
    let account = values
        .next()
        .filter(|_| values.next().is_none())
        .and_then(|value| {
            accounts
                .iter()
                .find(|a| value.as_bytes() == a.authorization.as_bytes())
        });
    let Some(account) = account else {
        return (
            StatusCode::UNAUTHORIZED,
            [(header::WWW_AUTHENTICATE, "Bearer")],
        )
            .into_response();
    };
    let service = account.service.clone();
    request.headers_mut().remove(header::AUTHORIZATION);
    http_service::serve(service, request).await
}

#[cfg(unix)]
fn prepare_dir(path: &Path) -> std::io::Result<()> {
    use std::os::unix::fs::DirBuilderExt;
    std::fs::DirBuilder::new().mode(0o700).create(path)
}
#[cfg(not(unix))]
fn prepare_dir(_path: &Path) -> std::io::Result<()> {
    Err(std::io::Error::other(
        "demo needs private directory permissions",
    ))
}

pub async fn serve(gateway: Gateway, port: u16, dir: &Path) -> Result<(), &'static str> {
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", port))
        .await
        .map_err(|_| "cannot bind demo listener")?;
    let addr = listener
        .local_addr()
        .map_err(|_| "cannot get demo address")?;
    prepare_dir(dir).map_err(|_| "demo needs a new private directory")?;
    let mut accounts = vec![];
    for subject in ["developer", "guest"] {
        let secret = format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple());
        std::fs::write(dir.join(format!("{subject}.token")), &secret)
            .map_err(|_| "cannot create demo credential")?;
        let gateway = gateway.clone();
        let service = HttpService::new(
            move || {
                Ok(gateway.bind(Principal {
                    issuer: "demo".into(),
                    subject: subject.into(),
                }))
            },
            Default::default(),
            StreamableHttpServerConfig::default()
                .with_allowed_hosts([addr.to_string(), format!("localhost:{}", addr.port())]),
        );
        accounts.push(Account {
            authorization: format!("Bearer {secret}"),
            service,
        });
    }
    let app = Router::new()
        .route("/mcp", any(route))
        .with_state(Arc::new(accounts));
    std::fs::write(dir.join("endpoint"), format!("http://{addr}/mcp"))
        .map_err(|_| "cannot write demo endpoint")?;
    eprintln!("demo listening at http://{addr}/mcp");
    axum::serve(listener, app)
        .await
        .map_err(|_| "demo server failed")
}
