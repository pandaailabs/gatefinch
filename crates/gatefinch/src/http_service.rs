//! Streamable HTTP handling after the caller has bound the correct identity.
use crate::handler::Session;
use axum::{
    extract::Request,
    http::{Method, StatusCode},
    response::{IntoResponse, Response},
};
use rmcp::transport::streamable_http_server::{
    StreamableHttpService, session::local::LocalSessionManager,
};
use tower::ServiceExt;

pub(crate) type HttpService = StreamableHttpService<Session, LocalSessionManager>;

pub(crate) async fn serve(service: HttpService, request: Request) -> Response {
    let closing = request.method() == Method::DELETE;
    let mut response = match service.oneshot(request).await {
        Ok(response) => response.into_response(),
        Err(never) => match never {},
    };
    // rmcp 1.8 waits for close_session and returns an empty 202. Some MCP
    // clients expect 204 for a completed DELETE. Keep notification POSTs at 202.
    if closing && response.status() == StatusCode::ACCEPTED {
        *response.status_mut() = StatusCode::NO_CONTENT;
    }
    response
}
