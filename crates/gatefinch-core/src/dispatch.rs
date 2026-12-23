//! Gateway-side execution. No transport retries or user-provided error strings.
use rmcp::model::CallToolResult;
use serde::Serialize;
use serde_json::json;
use tokio::time::{Instant, timeout_at};
use uuid::Uuid;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Failure {
    Denied,
    InvalidArguments,
    NotFound,
    RateLimited,
    OutputLimit,
    Unavailable,
    SchemaMismatch,
    Conflict,
    DeadlineBeforeSend,
    Cancelled,
    UpstreamTimeout,
    Transport,
    ToolError,
}

impl Failure {
    fn classify(result: &CallToolResult) -> Self {
        let raw = result.structured_content.as_ref();
        // Only recognize explicit codes. Never infer a cause from free text.
        let code = ["/error_type", "/error/code", "/code"]
            .iter()
            .find_map(|p| raw?.pointer(p)?.as_str());
        match code {
            Some("invalid_arguments" | "invalid_params" | "validation_error") => {
                Self::InvalidArguments
            }
            Some("permission_denied" | "forbidden") => Self::Denied,
            Some("not_found") => Self::NotFound,
            Some("output_limit") => Self::OutputLimit,
            Some("schema_mismatch") => Self::SchemaMismatch,
            Some("conflict") => Self::Conflict,
            Some("unavailable") => Self::Unavailable,
            Some("rate_limited") => Self::RateLimited,
            Some("timeout" | "upstream_timeout") => Self::UpstreamTimeout,
            _ => Self::ToolError,
        }
    }

    fn action(self) -> &'static str {
        match self {
            Self::Denied => "check_access",
            Self::InvalidArguments => "inspect_input_schema",
            Self::NotFound => "verify_target",
            Self::OutputLimit => "narrow_result_without_replaying_writes",
            Self::SchemaMismatch => "inspect_database_schema",
            Self::Conflict => "check_existing_record",
            Self::Unavailable => "check_source_health",
            Self::RateLimited => "wait_before_retry",
            Self::DeadlineBeforeSend => "check_deadline",
            Self::UpstreamTimeout | Self::Transport | Self::Cancelled => {
                "verify_outcome_before_retry"
            }
            Self::ToolError => "inspect_tool_contract",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Stage {
    Authorization,
    BeforeSend,
    Transport,
    Tool,
}

/// Caller-supplied request bodies, credentials and results never enter this record.
#[derive(Debug, Serialize)]
pub struct Audit {
    pub request_id: Uuid,
    pub stage: Stage,
    pub failure: Option<Failure>,
    pub elapsed_ms: u128,
    pub attempts: u8,
}

pub struct Outcome {
    pub result: CallToolResult,
    pub audit: Audit,
}

#[derive(Debug)]
pub struct TransportFailure;

/// Pass a fresh policy check for the resolved tool, even on a catalog cache hit.
/// The request deadline includes time already spent in the caller's queue.
pub async fn dispatch<F, Fut>(
    authorize: impl FnOnce() -> bool,
    deadline: Instant,
    send: F,
) -> Outcome
where
    F: FnOnce() -> Fut,
    Fut: Future<Output = Result<CallToolResult, TransportFailure>>,
{
    dispatch_checked(
        || {
            if authorize() {
                Ok(())
            } else {
                Err(Failure::Denied)
            }
        },
        deadline,
        std::future::pending(),
        send,
    )
    .await
}

pub(crate) async fn dispatch_checked<F, Fut>(
    admit: impl FnOnce() -> Result<(), Failure>,
    deadline: Instant,
    cancelled: impl Future<Output = ()>,
    send: F,
) -> Outcome
where
    F: FnOnce() -> Fut,
    Fut: Future<Output = Result<CallToolResult, TransportFailure>>,
{
    let start = Instant::now();
    let request_id = Uuid::new_v4();
    let failed = |stage, failure: Failure, attempts| {
        let unknown = attempts > 0
            && matches!(
                failure,
                Failure::Transport | Failure::UpstreamTimeout | Failure::Cancelled
            );
        Outcome {
            result: CallToolResult::structured_error(json!({
                "error_type": failure,
                "request_id": request_id,
                "stage": stage,
                "next_action": if failure == Failure::Cancelled && attempts == 0 { "do_not_retry" } else { failure.action() },
                "outcome_unknown": unknown,
                "auto_retry": false,
                "truncated": failure == Failure::OutputLimit,
            })),
            audit: Audit {
                request_id,
                stage,
                failure: Some(failure),
                elapsed_ms: start.elapsed().as_millis(),
                attempts,
            },
        }
    };
    if let Err(reason) = admit() {
        return failed(
            if reason == Failure::Denied {
                Stage::Authorization
            } else {
                Stage::BeforeSend
            },
            reason,
            0,
        );
    }
    if deadline <= Instant::now() {
        return failed(Stage::BeforeSend, Failure::DeadlineBeforeSend, 0);
    }
    // A cancellation already delivered to this session must win before the
    // first poll. Once the backend is entered a write may have taken effect.
    let mut started = false;
    let result = tokio::select! {
        biased;
        _ = cancelled => {
            return if started {
                failed(Stage::Transport, Failure::Cancelled, 1)
            } else {
                failed(Stage::BeforeSend, Failure::Cancelled, 0)
            };
        }
        result = timeout_at(deadline, async {
            started = true;
            send().await
        }) => result,
    };
    match result {
        Err(_) => failed(Stage::Transport, Failure::UpstreamTimeout, 1),
        Ok(Err(_)) => failed(Stage::Transport, Failure::Transport, 1),
        Ok(Ok(result)) if result.is_error == Some(true) => {
            failed(Stage::Tool, Failure::classify(&result), 1)
        }
        Ok(Ok(result)) => Outcome {
            result,
            audit: Audit {
                request_id,
                stage: Stage::Tool,
                failure: None,
                elapsed_ms: start.elapsed().as_millis(),
                attempts: 1,
            },
        },
    }
}
