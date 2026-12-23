use super::Auth;
use futures_util::stream::BoxStream;
use reqwest::header::{HeaderName, HeaderValue};
use rmcp::{
    model::ClientJsonRpcMessage,
    transport::streamable_http_client::{
        SseError, StreamableHttpClient, StreamableHttpError, StreamableHttpPostResponse,
    },
};
use sse_stream::Sse;
use std::{collections::HashMap, sync::Arc};
use tokio::time::Instant;

type HttpError = StreamableHttpError<reqwest::Error>;
type Headers = HashMap<HeaderName, HeaderValue>;
impl Auth {
    async fn bearer(&self) -> Result<String, HttpError> {
        self.access()
            .await
            .map_err(|_| StreamableHttpError::UnexpectedServerResponse("login required".into()))
    }
}
// Refresh affects subsequent messages only. Never repeat a tools/call after an HTTP error.
impl StreamableHttpClient for Auth {
    type Error = reqwest::Error;
    async fn post_message(
        &self,
        uri: Arc<str>,
        msg: ClientJsonRpcMessage,
        id: Option<Arc<str>>,
        _: Option<String>,
        headers: Headers,
    ) -> Result<StreamableHttpPostResponse, HttpError> {
        // Cancellation must never consume a rotating grant or wait for an
        // account switch. Only use an existing credential from this session.
        if gatefinch_http_client::is_cancellation(&msg) {
            let bearer = self
                .grant
                .try_lock()
                .ok()
                .and_then(|state| state.as_ref().map(|g| g.tokens.access_token.clone()))
                .ok_or_else(|| {
                    StreamableHttpError::UnexpectedServerResponse("session unavailable".into())
                })?;
            return self
                .team
                .http
                .post_message(uri, msg, id, Some(bearer), headers)
                .await;
        }
        let bearer = self.bearer().await?;
        let result = self
            .team
            .http
            .post_message(uri, msg, id, Some(bearer.clone()), headers)
            .await;
        if matches!(result, Err(StreamableHttpError::AuthRequired(_))) {
            let mut state = self.grant.lock().await;
            if let Some(g) = state.as_mut().filter(|g| g.tokens.access_token == bearer) {
                g.refresh_at = Instant::now();
            }
        }
        result
    }
    async fn get_stream(
        &self,
        uri: Arc<str>,
        id: Arc<str>,
        last: Option<String>,
        _: Option<String>,
        headers: Headers,
    ) -> Result<BoxStream<'static, Result<Sse, SseError>>, HttpError> {
        self.team
            .http
            .get_stream(uri, id, last, Some(self.bearer().await?), headers)
            .await
    }
    async fn delete_session(
        &self,
        uri: Arc<str>,
        id: Arc<str>,
        _: Option<String>,
        headers: Headers,
    ) -> Result<(), HttpError> {
        let state = self.grant.lock().await;
        let Some(grant) = state.as_ref() else {
            return Ok(());
        };
        let token = grant.tokens.access_token.clone();
        drop(state);
        self.team
            .http
            .delete_session(uri, id, Some(token), headers)
            .await
    }
}
