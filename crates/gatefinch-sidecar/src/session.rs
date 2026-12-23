use crate::{
    connection::{Connection, Response, failure, invalid},
    profile::{Login, Profile},
    search::Lookup,
};
use gatefinch_core::runtime::valid_name;
use rmcp::model::JsonObject;
use serde_json::{Value, json};
use std::sync::Arc;
use tokio::sync::{Mutex, RwLock, watch};

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Run {
    name: String,
    arguments: JsonObject,
}

pub struct Sidecar {
    profile: Profile,
    switching: RwLock<()>,
    login: Mutex<()>,
    active: watch::Sender<Option<Arc<Connection>>>,
}
impl Sidecar {
    pub fn new(profile: Profile) -> Self {
        Self {
            profile,
            switching: RwLock::new(()),
            login: Mutex::new(()),
            active: watch::channel(None).0,
        }
    }

    fn busy() -> Response {
        failure(
            "login_in_progress",
            "wait_for_login_then_check_status",
            false,
        )
    }

    async fn switch(&self) -> Response {
        // Do not queue a call from the old account behind a browser prompt.
        let Ok(_switch) = self.switching.try_write() else {
            return Self::busy();
        };
        let previous = self.active.send_replace(None);
        if let Some(auth) = previous.as_ref().and_then(|s| s.auth.as_ref())
            && let Err(e) = auth.close().await
        {
            return e.response();
        }
        let session = match self.profile.login(Login::Interactive).await {
            Ok(session) => Arc::new(session),
            Err(error) => return error,
        };
        let status = session.status();
        self.active.send_replace(Some(session));
        Response::structured(status)
    }

    pub async fn request(
        &self,
        method: &str,
        args: JsonObject,
        cancelled: impl Future<Output = ()>,
    ) -> Response {
        if !matches!(method, "search_capabilities" | "run") && !args.is_empty() {
            return invalid();
        }
        if method == "status" {
            return Response::structured(
                self.active
                    .borrow()
                    .as_ref()
                    .map_or_else(|| json!({"logged_in":false}), |s| s.status()),
            );
        }
        if method == "open_login" {
            return self.switch().await;
        }
        let (session, mut changes) = {
            let Ok(_read) = self.switching.try_read() else {
                return Self::busy();
            };
            let _guard = self.login.lock().await;
            let existing = self.active.borrow().clone();
            let session = if let Some(existing) = existing {
                existing
            } else {
                // Bootstrap only local directory reads from a selected demo
                // profile. A first business call can only restore a team login.
                let intent = if matches!(method, "search_capabilities" | "doctor") {
                    Login::Directory
                } else {
                    Login::Restore
                };
                let restored = match self.profile.login(intent).await {
                    Ok(session) => Arc::new(session),
                    Err(error) => return error,
                };
                self.active.send_replace(Some(restored.clone()));
                restored
            };
            (session, self.active.subscribe())
        };
        if let Some(auth) = &session.auth
            && let Err(e) = auth.access().await
        {
            self.active.send_if_modified(|current| {
                if current.as_ref().is_some_and(|c| Arc::ptr_eq(c, &session)) {
                    current.take();
                    true
                } else {
                    false
                }
            });
            return e.response();
        }
        let changed = || {
            failure(
                "identity_changed",
                "verify_current_session",
                method == "run",
            )
        };
        // Do not interrupt a credential rotation. After login check cancellation
        // before issuing any tool request and while waiting for its result.
        let mut started = false;
        // Stop waiting even when revocation closes the old response stream without a reply.
        // Dropping a request cannot undo a write already accepted by the Gateway.
        let result = tokio::select! {
            biased;
            _ = changes.changed() => return changed(),
            _ = cancelled => {
                let unknown = started && method == "run";
                return failure("cancelled", if unknown {"verify_outcome_before_retry"} else {"do_not_retry"}, unknown)
            },
            response = async {
                started = true;
                Self::execute(&session, method, args).await
            } => response,
        };
        if changes.has_changed().unwrap_or(true) {
            return changed();
        }
        if serde_json::to_vec(&result).map_or(true, |b| b.len() > 16384) {
            return failure(
                "output_limit",
                "narrow_result_without_replaying_writes",
                method == "run",
            );
        }
        result
    }

    async fn execute(session: &Connection, method: &str, args: JsonObject) -> Response {
        match method {
            "doctor" => match session.list(true).await {
                Ok(tools) => Response::structured(
                    json!({"session":session.status(),"visible_tools":tools.len(),"protocol":"ok"}),
                ),
                Err(err) => err,
            },
            "search_capabilities" => {
                let Ok(search) = serde_json::from_value::<Lookup>(Value::Object(args)) else {
                    return invalid();
                };
                match session.list(false).await {
                    Ok(tools) => search.render(&tools),
                    Err(err) => err,
                }
            }
            "run" => {
                let Ok(run) = serde_json::from_value::<Run>(Value::Object(args)) else {
                    return invalid();
                };
                if !valid_name(&run.name) || !run.name.contains('.') {
                    return invalid();
                }
                session.run(run.name, run.arguments).await
            }
            _ => invalid(),
        }
    }
}
