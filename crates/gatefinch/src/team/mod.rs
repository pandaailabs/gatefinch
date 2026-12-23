//! Team-only HTTP listener behind a TLS terminator that preserves Host.
mod callback;
mod grants;
mod provider;

use crate::{
    handler::Gateway,
    http_service::{self, HttpService},
};
use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, Form, Query, Request, State},
    http::{StatusCode, header},
    middleware::{self, Next},
    response::{IntoResponse, Redirect, Response},
    routing::{any, get, post},
};
use base64::{Engine as _, engine::general_purpose::URL_SAFE_NO_PAD};
use callback::callback;
use gatefinch::identity::Team;
use grants::{Authorize, Exchange, Pending, Store};
use provider::IdentityProvider;

use serde::Deserialize;
use serde_json::json;
use sha2::{Digest, Sha256};
use std::{
    sync::{Arc, Mutex},
    time::Duration,
};
use uuid::Uuid;

type Shared = Arc<App>;
struct App {
    config: Team,
    gateway: Gateway,
    provider: IdentityProvider,
    store: Mutex<Store>,
}
fn random() -> String {
    let mut bytes = [0; 32];
    bytes[..16].copy_from_slice(Uuid::new_v4().as_bytes());
    bytes[16..].copy_from_slice(Uuid::new_v4().as_bytes());
    URL_SAFE_NO_PAD.encode(bytes)
}
fn challenge(input: &str) -> String {
    URL_SAFE_NO_PAD.encode(Sha256::digest(input.as_bytes()))
}
fn bad(code: &str) -> Response {
    (StatusCode::BAD_REQUEST, Json(json!({"error":code}))).into_response()
}

async fn guard(State(app): State<Shared>, req: Request, next: Next) -> Response {
    let host = app.config.public_origin.trim_start_matches("https://");
    let h = req.headers();
    if h.get_all(header::HOST).iter().count() != 1
        || h.get(header::HOST).and_then(|v| v.to_str().ok()) != Some(host)
        || h.get_all(header::ORIGIN)
            .iter()
            .any(|v| v != app.config.public_origin.as_str())
    {
        return StatusCode::FORBIDDEN.into_response();
    }
    let mut response = next.run(req).await;
    response
        .headers_mut()
        .insert(header::CACHE_CONTROL, "no-store".parse().unwrap());
    response
        .headers_mut()
        .insert(header::REFERRER_POLICY, "no-referrer".parse().unwrap());
    response
}

async fn protected(State(app): State<Shared>) -> Response {
    let base = &app.config.public_origin;
    Json(json!({"resource":format!("{base}/mcp"),"authorization_servers":[base],"scopes_supported":["mcp"],"bearer_methods_supported":["header"]})).into_response()
}
async fn metadata(State(app): State<Shared>) -> Response {
    let base = &app.config.public_origin;
    Json(json!({"issuer":base,"authorization_endpoint":format!("{base}/authorize"),"token_endpoint":format!("{base}/token"),
        "revocation_endpoint":format!("{base}/revoke"),"token_endpoint_auth_methods_supported":["none"],
        "response_types_supported":["code"],"code_challenge_methods_supported":["S256"],
        "grant_types_supported":["authorization_code","refresh_token"],"scopes_supported":["mcp"],
        "authorization_response_iss_parameter_supported":true})).into_response()
}

async fn authorize(
    State(app): State<Shared>,
    query: Result<Query<Authorize>, axum::extract::rejection::QueryRejection>,
) -> Response {
    let Ok(Query(client)) = query else {
        return bad("invalid_request");
    };
    if client.response_type != "code"
        || client.code_challenge_method != "S256"
        || client.code_challenge.len() != 43
        || URL_SAFE_NO_PAD
            .decode(&client.code_challenge)
            .map_or(true, |b| b.len() != 32)
        || client.resource != format!("{}/mcp", app.config.public_origin)
        || !app
            .config
            .accepts_redirect(&client.client_id, &client.redirect_uri)
        || client.scope.as_ref().is_some_and(|s| s != "mcp")
        || client.state.is_empty()
        || client.state.len() > 512
    {
        return bad("invalid_request");
    }
    let (oidc, target) = app.provider.start(&app.config);
    let browser = random();
    let cookie = format!(
        "__Host-gf-{}={browser}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=300",
        oidc.state
    );
    if !app.store.lock().unwrap().begin(Pending {
        client,
        oidc,
        browser,
    }) {
        return StatusCode::TOO_MANY_REQUESTS.into_response();
    }
    (
        [(header::SET_COOKIE, cookie)],
        Redirect::to(target.as_str()),
    )
        .into_response()
}

async fn token(
    State(app): State<Shared>,
    body: Result<Form<Exchange>, axum::extract::rejection::FormRejection>,
) -> Response {
    let Ok(Form(request)) = body else {
        return bad("invalid_request");
    };
    match app
        .store
        .lock()
        .unwrap()
        .exchange(request, &app.config, &app.gateway)
    {
        Some(tokens) => Json(tokens).into_response(),
        None => bad("invalid_grant"),
    }
}
#[derive(Deserialize)]
struct Revoke {
    token: String,
    client_id: String,
}
async fn revoke(
    State(app): State<Shared>,
    body: Result<Form<Revoke>, axum::extract::rejection::FormRejection>,
) -> Response {
    let Ok(Form(request)) = body else {
        return bad("invalid_request");
    };
    app.store
        .lock()
        .unwrap()
        .revoke(&request.token, &request.client_id);
    StatusCode::OK.into_response()
}

async fn mcp(State(app): State<Shared>, mut request: Request) -> Response {
    let h = request.headers();
    if h.get_all(header::AUTHORIZATION).iter().count() > 1
        || h.get_all("mcp-session-id").iter().count() > 1
    {
        return bad("ambiguous_headers");
    }
    let service = h
        .get(header::AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.strip_prefix("Bearer "))
        .and_then(|token| app.store.lock().unwrap().service(token));
    let Some(service) = service else {
        let challenge = format!(
            "Bearer resource_metadata=\"{}/.well-known/oauth-protected-resource/mcp\"",
            app.config.public_origin
        );
        return (
            StatusCode::UNAUTHORIZED,
            [(header::WWW_AUTHENTICATE, challenge)],
        )
            .into_response();
    };
    request.headers_mut().remove(header::AUTHORIZATION);
    request.headers_mut().remove(header::COOKIE);
    http_service::serve(service, request).await
}

pub async fn serve(gateway: Gateway, config: Team, port: u16) -> Result<(), &'static str> {
    let provider = IdentityProvider::discover(&config).await?;
    let app = Arc::new(App {
        config,
        gateway,
        provider,
        store: Mutex::new(Store::default()),
    });
    let cleanup = Arc::downgrade(&app);
    tokio::spawn(async move {
        loop {
            tokio::time::sleep(Duration::from_secs(60)).await;
            let Some(app) = cleanup.upgrade() else {
                break;
            };
            app.store.lock().unwrap().prune();
        }
    });
    let router = Router::new()
        .route("/.well-known/oauth-protected-resource", get(protected))
        .route("/.well-known/oauth-protected-resource/mcp", get(protected))
        .route("/.well-known/oauth-authorization-server", get(metadata))
        .route("/authorize", get(authorize))
        .route("/oidc/callback", get(callback))
        .route("/token", post(token))
        .route("/revoke", post(revoke))
        .route("/mcp", any(mcp))
        .layer(DefaultBodyLimit::max(16384))
        .layer(middleware::from_fn_with_state(app.clone(), guard))
        .with_state(app);
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", port))
        .await
        .map_err(|_| "cannot bind team listener")?;
    eprintln!(
        "team HTTP listening on {}",
        listener.local_addr().map_err(|_| "missing team address")?
    );
    axum::serve(listener, router)
        .await
        .map_err(|_| "team listener stopped")
}
