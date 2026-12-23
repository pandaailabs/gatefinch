use gatefinch_core::catalog::{Catalog, DiscoveryError, Scope};
use gatefinch_core::dispatch::{Failure, Stage, TransportFailure, dispatch};
use rmcp::model::{CallToolResult, Tool};
use serde_json::json;
use std::{
    cell::Cell,
    sync::{
        Arc,
        atomic::{AtomicUsize, Ordering},
    },
};
use tokio::time::{Duration, Instant, advance, sleep};

fn scope() -> Scope {
    Scope {
        gateway: "https://gateway.example".into(),
        issuer: "https://id.example".into(),
        subject: "member".into(),
        policy_revision: "r1".into(),
    }
}

fn tools(name: &str) -> Vec<Tool> {
    vec![serde_json::from_value(json!({"name":name,"inputSchema":{"type":"object"}})).unwrap()]
}

fn deadline() -> Instant {
    Instant::now() + Duration::from_secs(5)
}

#[tokio::test(start_paused = true)]
async fn forty_cold_readers_share_one_successful_refresh() {
    let cache = Arc::new(Catalog::default());
    let requests = Arc::new(AtomicUsize::new(0));
    let mut readers = tokio::task::JoinSet::new();
    for _ in 0..40 {
        let cache = cache.clone();
        let requests = requests.clone();
        readers.spawn(async move {
            cache
                .list(&scope(), deadline(), || async {
                    requests.fetch_add(1, Ordering::Relaxed);
                    sleep(Duration::from_millis(20)).await;
                    Ok(tools("issues.get"))
                })
                .await
                .unwrap()
        });
    }
    while let Some(result) = readers.join_next().await {
        assert_eq!(result.unwrap()[0].name, "issues.get");
    }
    assert_eq!(requests.load(Ordering::Relaxed), 1);
}

#[tokio::test(start_paused = true)]
async fn scope_change_never_reuses_another_directory() {
    let s = scope();
    for other in [
        Scope {
            subject: "guest".into(),
            ..s.clone()
        },
        Scope {
            gateway: "https://other.example".into(),
            ..s.clone()
        },
        Scope {
            issuer: "https://other-id.example".into(),
            ..s.clone()
        },
        Scope {
            policy_revision: "r2".into(),
            ..s.clone()
        },
    ] {
        let cache = Catalog::default();
        cache
            .list(&s, deadline(), || async { Ok(tools("builds.get")) })
            .await
            .unwrap();
        let got = cache
            .list(&other, deadline(), || async { Ok(tools("issues.get")) })
            .await
            .unwrap();
        assert_eq!(got[0].name, "issues.get");
    }
}

#[tokio::test(start_paused = true)]
async fn stale_or_empty_catalog_cannot_reveal_tools() {
    let cache = Catalog::default();
    let s = scope();
    cache
        .list(&s, deadline(), || async { Ok(tools("builds.get")) })
        .await
        .unwrap();
    advance(Duration::from_secs(60)).await;
    let outage = cache
        .list(&s, deadline(), || async {
            Err(DiscoveryError::Unavailable)
        })
        .await;
    assert_eq!(outage.unwrap_err(), DiscoveryError::Unavailable);
    let empty = cache.list(&s, deadline(), || async { Ok(vec![]) }).await;
    assert_eq!(empty.unwrap_err(), DiscoveryError::Empty);
    cache
        .list(&s, deadline(), || async { Ok(tools("issues.get")) })
        .await
        .unwrap();
    cache.invalidate().await;
    let logout = cache
        .list(&s, deadline(), || async {
            Err(DiscoveryError::Unauthorized)
        })
        .await;
    assert_eq!(logout.unwrap_err(), DiscoveryError::Unauthorized);
}

#[tokio::test(start_paused = true)]
async fn abandoned_refresh_does_not_block_a_later_fetch() {
    let cache = Catalog::default();
    let s = scope();
    let timeout = cache.list(&s, deadline(), std::future::pending).await;
    assert_eq!(timeout.unwrap_err(), DiscoveryError::Timeout);
    cache
        .list(&s, deadline(), || async { Ok(tools("issues.get")) })
        .await
        .unwrap();
}

#[tokio::test(start_paused = true)]
async fn fresh_policy_and_deadline_are_checked_before_any_send() {
    let ok = dispatch(
        || true,
        deadline(),
        || async { Ok(CallToolResult::structured(json!({"id":7}))) },
    )
    .await;
    assert_eq!(ok.result.structured_content.unwrap()["id"], 7);
    assert!(ok.audit.failure.is_none());
    for (allow, end, reason) in [
        (false, deadline(), Failure::Denied),
        (true, Instant::now(), Failure::DeadlineBeforeSend),
    ] {
        let out = dispatch(|| allow, end, || async { panic!("reached upstream") }).await;
        assert_eq!(out.audit.failure, Some(reason));
        assert_eq!(out.audit.attempts, 0);
        assert_eq!(
            out.result.structured_content.unwrap()["outcome_unknown"],
            false
        );
    }
}

#[tokio::test(start_paused = true)]
async fn slow_write_is_unknown_and_never_replayed() {
    let calls = Cell::new(0);
    let out = dispatch(
        || true,
        deadline(),
        || async {
            calls.set(calls.get() + 1);
            sleep(Duration::from_secs(300)).await;
            Ok(CallToolResult::structured(json!({})))
        },
    )
    .await;
    assert_eq!(out.audit.elapsed_ms, 5000);
    assert_eq!(out.audit.failure, Some(Failure::UpstreamTimeout));
    assert_eq!(out.audit.stage, Stage::Transport);
    let body = out.result.structured_content.unwrap();
    assert_eq!(body["outcome_unknown"], true);
    assert_eq!(body["auto_retry"], false);
    assert_eq!(calls.get(), 1);
}

#[tokio::test]
async fn transport_errors_are_separate_from_tool_failures() {
    let out = dispatch(|| true, deadline(), || async { Err(TransportFailure) }).await;
    assert_eq!(out.audit.failure, Some(Failure::Transport));
    assert_eq!(
        out.result.structured_content.unwrap()["next_action"],
        "verify_outcome_before_retry"
    );
}

#[tokio::test]
async fn safe_actions_without_leaking_raw_values() {
    for (payload, kind, action) in [
        (
            json!({"error_type":"invalid_arguments"}),
            Failure::InvalidArguments,
            "inspect_input_schema",
        ),
        (
            json!({"error":{"code":"permission_denied"}}),
            Failure::Denied,
            "check_access",
        ),
        (
            json!({"code":"rate_limited"}),
            Failure::RateLimited,
            "wait_before_retry",
        ),
        (
            json!({"code":"not_found"}),
            Failure::NotFound,
            "verify_target",
        ),
        (
            json!({"code":"timeout"}),
            Failure::UpstreamTimeout,
            "verify_outcome_before_retry",
        ),
        (
            json!({"code":"private-marker"}),
            Failure::ToolError,
            "inspect_tool_contract",
        ),
    ] {
        let mut payload = payload;
        payload["message"] = json!("private-marker timeout");
        let out = dispatch(
            || true,
            deadline(),
            || async { Ok(CallToolResult::structured_error(payload)) },
        )
        .await;
        assert_eq!(out.result.is_error, Some(true));
        assert_eq!(out.audit.stage, Stage::Tool);
        assert_eq!(out.audit.failure, Some(kind));
        let body = out.result.structured_content.as_ref().unwrap();
        assert_eq!(body["next_action"], action);
        assert_eq!(body["request_id"], out.audit.request_id.to_string());
        assert!(
            !serde_json::to_string(&(out.result, out.audit))
                .unwrap()
                .contains("private-marker")
        );
    }
}

#[tokio::test]
async fn free_text_cannot_select_a_recovery_action_or_leak_into_audit() {
    let out = dispatch(
        || true,
        deadline(),
        || async {
            Ok(CallToolResult::error(vec![rmcp::model::Content::text(
                "permission_denied timeout private-marker",
            )]))
        },
    )
    .await;
    assert_eq!(out.audit.failure, Some(Failure::ToolError));
    assert_eq!(
        out.result.structured_content.as_ref().unwrap()["next_action"],
        "inspect_tool_contract"
    );
    assert!(
        !serde_json::to_string(&(out.result, out.audit))
            .unwrap()
            .contains("private-marker")
    );
}

#[tokio::test(start_paused = true)]
async fn a_queued_reader_cannot_outlive_its_budget() {
    let cache = Arc::new(Catalog::default());
    let (started, ready) = tokio::sync::oneshot::channel();
    let leader = tokio::spawn({
        let cache = Arc::clone(&cache);
        async move {
            cache
                .list(&scope(), deadline(), || async {
                    started.send(()).unwrap();
                    sleep(Duration::from_secs(2)).await;
                    Ok(tools("issues.get"))
                })
                .await
        }
    });
    ready.await.unwrap();
    let expires = Instant::now() + Duration::from_secs(1);
    let waiter = cache
        .list(&scope(), expires, || async {
            panic!("queued request opened a second connection")
        })
        .await;
    assert_eq!(waiter.unwrap_err(), DiscoveryError::Timeout);
    assert_eq!(Instant::now(), expires);
    assert_eq!(leader.await.unwrap().unwrap()[0].name, "issues.get");
}
