//! Native-app authorization. Only the browser sees the authorization URL.
use super::{CLIENT, Error, challenge, random};
use axum::{
    Router,
    extract::{Query, State},
    http::{HeaderMap, StatusCode, header},
    routing::get,
};
use reqwest::Url;
use serde::Deserialize;
use std::{
    process::Stdio,
    sync::{Arc, Mutex},
    time::Duration,
};
use tokio::{net::TcpListener, process::Command, sync::oneshot, time::timeout};

type Authorization = Result<String, Error>;

struct Callback {
    host: String,
    state: String,
    issuer: String,
    sender: Mutex<Option<oneshot::Sender<Authorization>>>,
}
#[derive(Deserialize)]
struct Reply {
    state: String,
    iss: String,
    code: Option<String>,
    error: Option<String>,
}

async fn receive(
    State(cb): State<Arc<Callback>>,
    headers: HeaderMap,
    input: Result<Query<Reply>, axum::extract::rejection::QueryRejection>,
) -> (StatusCode, &'static str) {
    let invalid = (StatusCode::BAD_REQUEST, "Invalid login response.");
    let Ok(Query(reply)) = input else {
        return invalid;
    };
    if headers.get_all(header::HOST).iter().count() != 1
        || headers.get(header::HOST).and_then(|v| v.to_str().ok()) != Some(cb.host.as_str())
        || reply.state != cb.state
        || reply.iss != cb.issuer
    {
        return invalid;
    }
    let outcome = match (reply.code, reply.error.as_deref()) {
        (Some(code), None) if !code.is_empty() && code.len() <= 1024 => Ok(code),
        (None, Some("access_denied")) => Err(Error::LoginDenied),
        (None, Some("temporarily_unavailable" | "server_error")) => Err(Error::ProviderUnavailable),
        _ => return invalid,
    };
    let message = match outcome {
        Ok(_) => "Gatefinch received the login response. Return to your MCP client.",
        Err(Error::LoginDenied) => "Sign-in denied. Check your account and organization.",
        Err(_) => "Sign-in unavailable. Try again later.",
    };
    if cb
        .sender
        .lock()
        .unwrap()
        .take()
        .is_some_and(|s| s.send(outcome).is_ok())
    {
        (StatusCode::OK, message)
    } else {
        invalid
    }
}

pub struct Code {
    pub value: String,
    pub verifier: String,
    pub redirect: String,
}

pub async fn login(origin: &str, resource: &str, mut url: Url) -> Result<Code, Error> {
    let listener = TcpListener::bind(("127.0.0.1", 0))
        .await
        .map_err(|_| Error::Browser)?;
    let host = listener
        .local_addr()
        .map_err(|_| Error::Browser)?
        .to_string();
    let redirect = format!("http://{host}/callback");
    let verifier = random();
    let state = random();
    url.query_pairs_mut().extend_pairs([
        ("response_type", "code"),
        ("scope", "mcp"),
        ("client_id", CLIENT),
        ("redirect_uri", &redirect),
        ("resource", resource),
        ("state", &state),
        ("code_challenge_method", "S256"),
        ("code_challenge", &challenge(&verifier)),
    ]);
    let (tx, rx) = oneshot::channel();
    let cb = Callback {
        host,
        state,
        issuer: origin.into(),
        sender: Mutex::new(Some(tx)),
    };
    let router = Router::new()
        .route("/callback", get(receive))
        .with_state(Arc::new(cb));
    let (close, stop) = oneshot::channel::<()>();
    let server = axum::serve(listener, router).with_graceful_shutdown(async move {
        let _ = stop.await;
    });
    let mut browser = Command::new(if cfg!(target_os = "macos") {
        "open"
    } else {
        "xdg-open"
    })
    .arg(url.as_str())
    .stdin(Stdio::null())
    .stdout(Stdio::null())
    .stderr(Stdio::null())
    .spawn()
    .map_err(|_| Error::Browser)?;
    let run = async {
        let callback = async {
            let value = rx.await.map_err(|_| Error::Browser)?;
            let _ = close.send(());
            Ok::<_, Error>(value)
        };
        let serve = async { server.await.map_err(|_| Error::Browser) };
        let wait = async {
            if browser.wait().await.is_ok_and(|status| status.success()) {
                std::future::pending::<Authorization>().await
            } else {
                Err(Error::Browser)
            }
        };
        tokio::select! {
            result=async {tokio::try_join!(callback,serve)}=>result.and_then(|p|p.0),
            err=wait=>err,
        }
    };
    let value = timeout(Duration::from_secs(180), run)
        .await
        .map_err(|_| Error::LoginTimeout)??;
    Ok(Code {
        value,
        verifier,
        redirect,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn invalid_replies_leave_real_login_pending() {
        let (tx, mut rx) = oneshot::channel();
        let cb = Arc::new(Callback {
            host: "127.0.0.1:12345".into(),
            issuer: "https://id.example.org".into(),
            state: "request".into(),
            sender: Mutex::new(Some(tx)),
        });
        let valid = || Reply {
            iss: cb.issuer.clone(),
            state: cb.state.clone(),
            code: None,
            error: Some("access_denied".into()),
        };
        let deliver = |host: &'static str, reply: Reply| {
            let mut headers = HeaderMap::new();
            headers.insert(header::HOST, host.parse().unwrap());
            receive(State(cb.clone()), headers, Ok(Query(reply)))
        };
        let host = "127.0.0.1:12345";
        for (target, input) in [
            ("other.invalid", valid()),
            (
                host,
                Reply {
                    state: "other".into(),
                    ..valid()
                },
            ),
            (
                host,
                Reply {
                    iss: "https://other.invalid".into(),
                    ..valid()
                },
            ),
            (
                host,
                Reply {
                    code: Some("ambiguous".into()),
                    ..valid()
                },
            ),
            (
                host,
                Reply {
                    error: None,
                    ..valid()
                },
            ),
            (
                host,
                Reply {
                    error: Some("unknown".into()),
                    ..valid()
                },
            ),
        ] {
            assert_eq!(deliver(target, input).await.0, StatusCode::BAD_REQUEST);
            assert!(matches!(
                rx.try_recv(),
                Err(oneshot::error::TryRecvError::Empty)
            ));
        }
        assert_eq!(deliver(host, valid()).await.0, StatusCode::OK);
        assert!(matches!(rx.await, Ok(Err(Error::LoginDenied))));
        assert_eq!(deliver(host, valid()).await.0, StatusCode::BAD_REQUEST);
    }
}
