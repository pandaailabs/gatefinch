//! Only a bound, single-use transaction may redirect to a registered client.
use super::{Shared, bad, provider::LoginError};
use axum::{
    extract::{Query, State, rejection::QueryRejection},
    http::{HeaderMap, header},
    response::{IntoResponse, Redirect, Response},
};
use serde::Deserialize;
use url::Url;

#[derive(Deserialize)]
pub(super) struct Callback {
    code: Option<String>,
    error: Option<String>,
    state: String,
    iss: Option<String>,
}

impl Callback {
    fn valid(&self) -> bool {
        self.state.len() == 43
            && self
                .state
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
            && match (&self.code, &self.error) {
                (Some(code), None) => !code.is_empty(),
                (None, Some(error)) => !error.is_empty(),
                _ => false,
            }
    }
}

pub(super) async fn callback(
    State(app): State<Shared>,
    headers: HeaderMap,
    query: Result<Query<Callback>, QueryRejection>,
) -> Response {
    let Ok(Query(input)) = query else {
        return bad("invalid_callback");
    };
    if !input.valid() {
        return bad("invalid_callback");
    }
    let key = format!("__Host-gf-{}=", input.state);
    let Some(browser) = headers
        .get_all(header::COOKIE)
        .iter()
        .filter_map(|v| v.to_str().ok())
        .flat_map(|s| s.split(';'))
        .find_map(|p| p.trim().strip_prefix(&key))
    else {
        return bad("invalid_browser");
    };
    let Some(pending) = app.store.lock().unwrap().take(&input.state, browser) else {
        return bad("invalid_state");
    };

    let mut target = Url::parse(&pending.client.redirect_uri).expect("registered redirect");
    let state = pending.client.state.clone();
    // Do not redeem a foreign code or propagate provider errors and descriptions.
    let result = if input
        .iss
        .as_ref()
        .is_some_and(|s| s != &app.config.oidc.issuer())
    {
        Err(LoginError::Denied)
    } else if let Some(code) = input.code {
        app.provider
            .finish(&app.config, pending.oidc, &code)
            .await
            .and_then(|owner| {
                app.store
                    .lock()
                    .unwrap()
                    .authorize(pending.client, owner)
                    .ok_or(LoginError::Unavailable)
            })
    } else if matches!(
        input.error.as_deref(),
        Some("temporarily_unavailable" | "server_error")
    ) {
        Err(LoginError::Unavailable)
    } else {
        Err(LoginError::Denied)
    };
    let pair = match &result {
        Ok(code) => ("code", code.as_str()),
        Err(LoginError::Denied) => ("error", "access_denied"),
        Err(LoginError::Unavailable) => ("error", "temporarily_unavailable"),
    };
    target.query_pairs_mut().extend_pairs([
        pair,
        ("state", state.as_str()),
        ("iss", app.config.public_origin.as_str()),
    ]);
    let clear = format!("{key}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=0");
    ([(header::SET_COOKIE, clear)], Redirect::to(target.as_str())).into_response()
}
