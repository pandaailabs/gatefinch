use async_trait::async_trait;
use gatefinch_core::{
    dispatch::{Failure, Stage, TransportFailure},
    runtime::*,
};
use rmcp::model::{CallToolResult, JsonObject, Tool};
use serde_json::json;
use std::{collections::BTreeMap, sync::Arc, time::Duration};
use tokio::{
    sync::{Notify, Semaphore},
    time::Instant,
};

struct Upstream {
    started: Notify,
    release: Notify,
}
#[async_trait]
impl Backend for Upstream {
    fn tools(&self) -> Vec<Tool> {
        vec![serde_json::from_value(json!({"name":"get","inputSchema":{"type":"object"}})).unwrap()]
    }
    async fn call(
        &self,
        _: &str,
        args: JsonObject,
        _deadline: tokio::time::Instant,
    ) -> Result<CallToolResult, TransportFailure> {
        if args.contains_key("wait") {
            self.started.notify_one();
            self.release.notified().await;
        }
        Ok(CallToolResult::structured(json!(args)))
    }
}

fn user(issuer: &str) -> Principal {
    Principal {
        issuer: issuer.into(),
        subject: "member".into(),
    }
}
fn role(deny: bool) -> Role {
    Role {
        members: vec![user("team")],
        allow: vec!["source.get".into()],
        deny: if deny {
            vec!["source.get".into()]
        } else {
            vec![]
        },
    }
}
fn plan(revision: u64, backend: Arc<Upstream>, roles: Vec<Role>) -> Plan {
    let route = Route {
        aliases: Default::default(),
        enabled: true,
        backend,
        names: ["get".to_owned()].into(),
        timeout: Duration::from_secs(5),
        max_bytes: 1024,
        capacity: Arc::new(Semaphore::new(1)),
    };
    Plan::compile(revision, BTreeMap::from([("source".into(), route)]), roles).unwrap()
}
fn upstream() -> Arc<Upstream> {
    Arc::new(Upstream {
        started: Notify::new(),
        release: Notify::new(),
    })
}
fn end() -> Instant {
    Instant::now() + Duration::from_secs(3)
}

#[tokio::test]
async fn policy_is_shared_by_list_and_call_and_denies_win_across_roles() {
    let backend = upstream();
    let runtime = Runtime::new(plan(1, backend.clone(), vec![role(false)]));
    assert_eq!(runtime.list(&user("team")).len(), 1);
    assert!(runtime.list(&user("other")).is_empty());
    let (_, out) = runtime
        .call(&user("other"), "source.get", JsonObject::new(), end())
        .await;
    assert_eq!(out.audit.attempts, 0);
    runtime.install(plan(2, backend, vec![role(true), role(false)]));
    assert!(runtime.list(&user("team")).is_empty());
    let (rev, out) = runtime
        .call(&user("team"), "source.get", JsonObject::new(), end())
        .await;
    assert_eq!(
        (rev, out.audit.failure, out.audit.attempts),
        (2, Some(Failure::Denied), 0)
    );
}

#[tokio::test(start_paused = true)]
async fn revocation_does_not_wait_for_active_calls_or_admit_new_ones() {
    let backend = upstream();
    let runtime = Arc::new(Runtime::new(plan(1, backend.clone(), vec![role(false)])));
    let task = tokio::spawn({
        let rt = runtime.clone();
        async move {
            let args = JsonObject::from_iter([("wait".into(), json!(true))]);
            rt.call(&user("team"), "source.get", args, end()).await
        }
    });
    backend.started.notified().await;
    let (_, busy) = runtime
        .call(&user("team"), "source.get", JsonObject::new(), end())
        .await;
    assert_eq!(
        (busy.audit.stage, busy.audit.failure, busy.audit.attempts),
        (Stage::BeforeSend, Some(Failure::RateLimited), 0)
    );
    runtime.install(plan(2, backend.clone(), vec![]));
    let (_, out) = runtime
        .call(&user("team"), "source.get", JsonObject::new(), end())
        .await;
    assert_eq!(out.audit.failure, Some(Failure::Denied));
    backend.release.notify_one();
    let (revision, done) = task.await.unwrap();
    assert_eq!((revision, done.audit.failure), (1, None));
}

#[tokio::test(start_paused = true)]
async fn deadline_releases_capacity_and_oversize_response_is_not_echoed() {
    let rt = Runtime::new(plan(1, upstream(), vec![role(false)]));
    let args = JsonObject::from_iter([("wait".into(), json!(true))]);
    let (_, slow) = rt.call(&user("team"), "source.get", args, end()).await;
    assert_eq!(slow.audit.failure, Some(Failure::UpstreamTimeout));
    let args = JsonObject::from_iter([("private-marker".into(), json!("x".repeat(2048)))]);
    let (_, out) = rt.call(&user("team"), "source.get", args, end()).await;
    assert_eq!(out.audit.failure, Some(Failure::OutputLimit));
    assert_eq!(
        out.result.structured_content.as_ref().unwrap()["truncated"],
        true
    );
    assert!(
        !serde_json::to_string(&out.result)
            .unwrap()
            .contains("private-marker")
    );
}

#[tokio::test(start_paused = true)]
async fn cancelling_an_in_flight_task_returns_its_only_slot_without_reloading() {
    let backend = upstream();
    let runtime = Arc::new(Runtime::new(plan(1, backend.clone(), vec![role(false)])));
    let task = tokio::spawn({
        let rt = runtime.clone();
        async move {
            let args = JsonObject::from_iter([("wait".into(), json!(true))]);
            rt.call(&user("team"), "source.get", args, end()).await
        }
    });
    backend.started.notified().await;
    let call = || {
        let rt = runtime.clone();
        async move {
            rt.call(&user("team"), "source.get", JsonObject::new(), end())
                .await
        }
    };
    let (_, busy) = call().await;
    assert_eq!(
        (busy.audit.failure, busy.audit.attempts),
        (Some(Failure::RateLimited), 0)
    );
    task.abort();
    assert!(matches!(task.await, Err(e) if e.is_cancelled()));
    let (revision, next) = call().await;
    assert_eq!(
        (revision, next.audit.failure, next.audit.attempts),
        (1, None, 1)
    );
}

#[tokio::test(start_paused = true)]
async fn cancelled_before_send_never_enters_the_backend() {
    let rt = Runtime::new(plan(1, upstream(), vec![role(false)]));
    let (_, out) = rt
        .call_cancellable(
            &user("team"),
            "source.get",
            JsonObject::new(),
            end(),
            std::future::ready(()),
        )
        .await;
    assert_eq!(
        (out.audit.stage, out.audit.failure, out.audit.attempts),
        (Stage::BeforeSend, Some(Failure::Cancelled), 0)
    );
    let body = out.result.structured_content.unwrap();
    assert_eq!(body["next_action"], "do_not_retry");
    assert_eq!(body["outcome_unknown"], false);
    assert_eq!(body["auto_retry"], false);
}

#[tokio::test(start_paused = true)]
async fn cancelled_while_waiting_records_an_uncertain_outcome_and_frees_capacity() {
    let backend = upstream();
    let rt = Runtime::new(plan(1, backend.clone(), vec![role(false)]));
    let args = JsonObject::from_iter([("wait".into(), json!(true))]);
    let (_, out) = rt
        .call_cancellable(
            &user("team"),
            "source.get",
            args,
            end(),
            backend.started.notified(),
        )
        .await;
    assert_eq!(
        (out.audit.stage, out.audit.failure, out.audit.attempts),
        (Stage::Transport, Some(Failure::Cancelled), 1)
    );
    let body = out.result.structured_content.unwrap();
    assert_eq!(body["next_action"], "verify_outcome_before_retry");
    assert_eq!(body["outcome_unknown"], true);
    assert_eq!(body["auto_retry"], false);
    let (_, next) = rt
        .call(&user("team"), "source.get", JsonObject::new(), end())
        .await;
    assert_eq!((next.audit.failure, next.audit.attempts), (None, 1));
}
