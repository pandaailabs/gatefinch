//! rmcp queues requests in a background HTTP worker. Bind each tool call and
//! directory page to its caller without transmitting the local cancellation state.
use futures_util::{StreamExt, stream::BoxStream};
use reqwest::header::{HeaderName, HeaderValue};
use rmcp::{
    Peer, RoleClient, ServiceError,
    model::{
        CallToolRequest, CallToolRequestParams, CallToolResult, ClientJsonRpcMessage,
        ClientNotification, ClientRequest, ListToolsRequest, ListToolsResult,
        PaginatedRequestParams, ServerResult,
    },
    service::{PeerRequestOptions, RequestHandle},
    transport::streamable_http_client::{
        SseError, StreamableHttpClient, StreamableHttpError, StreamableHttpPostResponse,
    },
};
use sse_stream::Sse;
use std::{collections::HashMap, sync::Arc};
use tokio::time::Instant;
use tokio_util::sync::CancellationToken;

#[derive(Clone)]
struct Lifetime {
    cancel: CancellationToken,
    deadline: Instant,
}
impl Lifetime {
    fn new(deadline: Instant) -> Self {
        Self {
            cancel: CancellationToken::new(),
            deadline,
        }
    }
}

// A dropped future (deadline, account switch or explicit cancellation) must
// release the local worker and notify the peer using its own request ID.
// Never forward the client reason or wait for the remote handler to finish.
struct ActiveCall {
    lifetime: Lifetime,
    pending: Option<RequestHandle<RoleClient>>,
}

impl Drop for ActiveCall {
    fn drop(&mut self) {
        self.lifetime.cancel.cancel();
        if let Some(request) = self.pending.take()
            && let Ok(runtime) = tokio::runtime::Handle::try_current()
        {
            runtime.spawn(async move {
                let _ =
                    tokio::time::timeout(std::time::Duration::from_secs(1), request.cancel(None))
                        .await;
            });
        }
    }
}

pub async fn call_tool(
    peer: &Peer<RoleClient>,
    params: CallToolRequestParams,
    deadline: Instant,
) -> Result<CallToolResult, ServiceError> {
    let mut active = ActiveCall {
        lifetime: Lifetime::new(deadline),
        pending: None,
    };
    let mut request = CallToolRequest::new(params);
    request.extensions.insert(active.lifetime.clone());
    let handle = peer
        .send_cancellable_request(
            ClientRequest::CallToolRequest(request),
            PeerRequestOptions::no_options(),
        )
        .await?;
    // No SDK timeout/progress watcher is installed. Keep the handle available
    // until the response arrives so cancellation can target this exact call.
    let response = (&mut active.pending.insert(handle).rx).await;
    active.pending.take();
    match response.map_err(|_| ServiceError::TransportClosed)?? {
        ServerResult::CallToolResult(result) => Ok(result),
        _ => Err(ServiceError::UnexpectedResponse),
    }
}

pub async fn list_tools(
    peer: &Peer<RoleClient>,
    params: Option<PaginatedRequestParams>,
    deadline: Instant,
) -> Result<ListToolsResult, ServiceError> {
    let lifetime = Lifetime::new(deadline);
    let _guard = lifetime.cancel.clone().drop_guard();
    let mut request = ListToolsRequest {
        params,
        ..Default::default()
    };
    request.extensions.insert(lifetime);
    match peer
        .send_request(ClientRequest::ListToolsRequest(request))
        .await?
    {
        ServerResult::ListToolsResult(result) => Ok(result),
        _ => Err(ServiceError::UnexpectedResponse),
    }
}

type Headers = HashMap<HeaderName, HeaderValue>;
#[derive(Clone)]
pub struct BoundClient<C> {
    http: C,
    control_slots: Arc<tokio::sync::Semaphore>,
}

impl<C> BoundClient<C> {
    pub fn new(http: C) -> Self {
        Self {
            http,
            // Per transport. A stalled peer cannot consume another session's budget.
            control_slots: Arc::new(tokio::sync::Semaphore::new(16)),
        }
    }
}

pub fn is_cancellation(msg: &ClientJsonRpcMessage) -> bool {
    matches!(msg, ClientJsonRpcMessage::Notification(n)
        if matches!(n.notification, ClientNotification::CancelledNotification(_)))
}

impl<C: StreamableHttpClient + Sync> StreamableHttpClient for BoundClient<C> {
    type Error = C::Error;
    async fn post_message(
        &self,
        uri: Arc<str>,
        msg: ClientJsonRpcMessage,
        id: Option<Arc<str>>,
        auth: Option<String>,
        headers: Headers,
    ) -> Result<StreamableHttpPostResponse, StreamableHttpError<C::Error>> {
        // rmcp serializes POSTs. A peer can ignore cancellation, so never
        // hold its data path waiting for a control acknowledgement. Accepted
        // here means queued locally and never implies a successful rollback.
        if is_cancellation(&msg) {
            let slot = self
                .control_slots
                .clone()
                .try_acquire_owned()
                .map_err(|_| {
                    StreamableHttpError::UnexpectedServerResponse("cancellation queue full".into())
                })?;
            let http = self.http.clone();
            tokio::spawn(async move {
                let _slot = slot;
                let _ = tokio::time::timeout(
                    std::time::Duration::from_secs(1),
                    http.post_message(uri, msg, id, auth, headers),
                )
                .await;
            });
            return Ok(StreamableHttpPostResponse::Accepted);
        }
        let lifetime = if let ClientJsonRpcMessage::Request(request) = &msg {
            match &request.request {
                ClientRequest::CallToolRequest(r) => Some(&r.extensions),
                ClientRequest::ListToolsRequest(r) => Some(&r.extensions),
                _ => None,
            }
        } else {
            None
        };
        let Some(extensions) = lifetime else {
            return self.http.post_message(uri, msg, id, auth, headers).await;
        };
        // A missing extension fails closed, including if an SDK upgrade drops it.
        let aborted =
            || StreamableHttpError::UnexpectedServerResponse("request no longer active".into());
        let lifetime = extensions.get::<Lifetime>().cloned().ok_or_else(aborted)?;
        if Instant::now() >= lifetime.deadline || lifetime.cancel.is_cancelled() {
            return Err(aborted());
        }
        // The caller's timeout owns the error classification. Stopping this future
        // releases the worker even if the remote server is still processing the POST.
        let result = tokio::select! {
            biased;
            _=lifetime.cancel.cancelled()=>return Err(aborted()),
            result=self.http.post_message(uri,msg,id,auth,headers)=>result?,
        };
        match result {
            StreamableHttpPostResponse::Sse(stream, session) => {
                Ok(StreamableHttpPostResponse::Sse(
                    stream.take_until(lifetime.cancel.cancelled_owned()).boxed(),
                    session,
                ))
            }
            other => Ok(other),
        }
    }
    async fn delete_session(
        &self,
        uri: Arc<str>,
        id: Arc<str>,
        auth: Option<String>,
        headers: Headers,
    ) -> Result<(), StreamableHttpError<C::Error>> {
        self.http.delete_session(uri, id, auth, headers).await
    }
    async fn get_stream(
        &self,
        uri: Arc<str>,
        id: Arc<str>,
        last: Option<String>,
        auth: Option<String>,
        headers: Headers,
    ) -> Result<BoxStream<'static, Result<Sse, SseError>>, StreamableHttpError<C::Error>> {
        self.http.get_stream(uri, id, last, auth, headers).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use rmcp::model::{CancelledNotification, CancelledNotificationParam, NumberOrString};
    use std::{net::TcpListener, time::Duration};

    #[tokio::test]
    async fn cancellation_budget_is_local_and_returns_after_a_stalled_post() {
        let socket = TcpListener::bind("127.0.0.1:0").unwrap();
        let uri: Arc<str> = format!("http://{}/mcp", socket.local_addr().unwrap()).into();
        let http = reqwest::Client::builder().no_proxy().build().unwrap();
        let first = BoundClient::new(http.clone());
        let second = BoundClient::new(http);
        let _busy = first
            .control_slots
            .clone()
            .try_acquire_many_owned(16)
            .unwrap();
        let cancel = ClientJsonRpcMessage::notification(
            CancelledNotification::new(CancelledNotificationParam {
                request_id: NumberOrString::Number(3),
                reason: None,
            })
            .into(),
        );
        assert!(
            first
                .clone()
                .post_message(uri.clone(), cancel.clone(), None, None, Headers::new())
                .await
                .is_err()
        );
        let accepted = second
            .post_message(uri, cancel, None, None, Headers::new())
            .await
            .unwrap();
        assert!(matches!(accepted, StreamableHttpPostResponse::Accepted));
        assert_eq!(second.control_slots.available_permits(), 15);
        let _all = tokio::time::timeout(
            Duration::from_secs(3),
            second.control_slots.acquire_many(16),
        )
        .await
        .unwrap()
        .unwrap();
        assert_eq!(first.control_slots.available_permits(), 0);
    }

    #[tokio::test]
    async fn queued_requests_require_a_live_caller_before_connecting() {
        let socket = TcpListener::bind("127.0.0.1:0").unwrap();
        socket.set_nonblocking(true).unwrap();
        let uri: Arc<str> = format!("http://{}/mcp", socket.local_addr().unwrap()).into();
        let client = BoundClient::new(
            reqwest::Client::builder()
                .no_proxy()
                .timeout(Duration::from_secs(1))
                .build()
                .unwrap(),
        );
        let cancelled = Lifetime::new(Instant::now() + Duration::from_secs(5));
        cancelled.cancel.cancel();
        for marker in [None, Some(cancelled), Some(Lifetime::new(Instant::now()))] {
            let mut call = CallToolRequest::new(CallToolRequestParams::new("write"));
            let mut list = ListToolsRequest::default();
            if let Some(marker) = marker {
                call.extensions.insert(marker.clone());
                list.extensions.insert(marker);
            }
            for request in [
                ClientRequest::CallToolRequest(call),
                ClientRequest::ListToolsRequest(list),
            ] {
                let message = ClientJsonRpcMessage::request(request, NumberOrString::Number(1));
                let result = client
                    .post_message(uri.clone(), message, None, None, Headers::new())
                    .await;
                assert!(matches!(
                    result,
                    Err(StreamableHttpError::UnexpectedServerResponse(_))
                ));
            }
        }
        assert_eq!(
            socket.accept().unwrap_err().kind(),
            std::io::ErrorKind::WouldBlock
        );
    }
}
