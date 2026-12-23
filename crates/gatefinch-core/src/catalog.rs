//! One cache per Sidecar instance. Never use a discovery snapshot to authorize a call.
use rmcp::model::Tool;
use std::{sync::Arc, time::Duration};
use tokio::{
    sync::Mutex,
    time::{Instant, timeout_at},
};

#[derive(Clone, PartialEq, Eq)]
pub struct Scope {
    pub gateway: String,
    pub issuer: String,
    pub subject: String,
    pub policy_revision: String,
}

struct Snapshot {
    scope: Scope,
    tools: Arc<[Tool]>,
    expires: Instant,
}

#[derive(Debug, PartialEq, Eq)]
pub enum DiscoveryError {
    Timeout,
    Unauthorized,
    Unavailable,
    Empty,
}

#[derive(Default)]
pub struct Catalog {
    snapshot: Mutex<Option<Snapshot>>,
}

impl Catalog {
    /// Call on logout, policy change or tool-list invalidation.
    pub async fn invalidate(&self) {
        *self.snapshot.lock().await = None;
    }

    /// The loader must collect all pages under the given identity.
    /// Waiting for another refresh consumes the same budget as fetching.
    pub async fn list<F, Fut>(
        &self,
        scope: &Scope,
        deadline: Instant,
        fetch: F,
    ) -> Result<Arc<[Tool]>, DiscoveryError>
    where
        F: FnOnce() -> Fut,
        Fut: Future<Output = Result<Vec<Tool>, DiscoveryError>>,
    {
        let mut slot = timeout_at(deadline, self.snapshot.lock())
            .await
            .map_err(|_| DiscoveryError::Timeout)?;
        let now = Instant::now();
        if now >= deadline {
            return Err(DiscoveryError::Timeout);
        }
        if let Some(hit) = slot.as_ref()
            && hit.scope == *scope
            && now < hit.expires
        {
            return Ok(Arc::clone(&hit.tools));
        }
        // Expiry starts before discovery. A slow response must not extend permissions.
        let expires = now + Duration::from_secs(60);
        *slot = None;
        let tools = timeout_at(deadline.min(expires), fetch())
            .await
            .map_err(|_| DiscoveryError::Timeout)??;
        if Instant::now() >= expires.min(deadline) {
            return Err(DiscoveryError::Timeout);
        }
        if tools.is_empty() {
            return Err(DiscoveryError::Empty);
        }
        let tools: Arc<[Tool]> = tools.into();
        *slot = Some(Snapshot {
            scope: scope.clone(),
            tools: Arc::clone(&tools),
            expires,
        });
        Ok(tools)
    }
}
