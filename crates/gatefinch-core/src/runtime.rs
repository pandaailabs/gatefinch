//! Transport-independent access decisions. Only trusted ingress constructs a Principal.
use crate::dispatch::{Failure, Outcome, TransportFailure, dispatch_checked};
use arc_swap::ArcSwap;
use async_trait::async_trait;
use rmcp::model::{CallToolResult, JsonObject, Tool};
use serde::Deserialize;
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
    time::Duration,
};
use tokio::{sync::Semaphore, time::Instant};

#[derive(Clone, Deserialize, Eq, PartialEq, Ord, PartialOrd)]
#[serde(deny_unknown_fields)]
pub struct Principal {
    pub issuer: String,
    pub subject: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Role {
    pub members: Vec<Principal>,
    pub allow: Vec<String>,
    #[serde(default)]
    pub deny: Vec<String>,
}

#[derive(Default)]
struct Grants {
    allow: BTreeSet<String>,
    deny: BTreeSet<String>,
}

#[async_trait]
pub trait Backend: Send + Sync {
    /// In-memory only. Return original, unqualified tool names.
    fn tools(&self) -> Vec<Tool>;
    fn exposes(&self, name: &str) -> bool {
        self.tools().iter().any(|t| t.name == name)
    }
    async fn call(
        &self,
        name: &str,
        args: JsonObject,
        deadline: tokio::time::Instant,
    ) -> Result<CallToolResult, TransportFailure>;
}

pub struct Route {
    pub enabled: bool,
    pub backend: Arc<dyn Backend>,
    pub names: BTreeSet<String>,
    pub aliases: BTreeMap<String, Vec<String>>,
    pub timeout: Duration,
    pub max_bytes: usize,
    pub capacity: Arc<Semaphore>,
}

pub struct Plan {
    pub revision: u64,
    routes: BTreeMap<String, Route>,
    grants: BTreeMap<Principal, Grants>,
}

pub fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 128
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_-.".contains(&b))
}

impl Plan {
    pub fn compile(
        revision: u64,
        routes: BTreeMap<String, Route>,
        roles: Vec<Role>,
    ) -> Result<Self, &'static str> {
        let mut known = BTreeSet::new();
        for (alias, route) in &routes {
            if !valid_name(alias) || alias.contains('.') || route.names.is_empty() {
                return Err("invalid source alias or empty tool set");
            }
            for (name, aliases) in &route.aliases {
                if !route.names.contains(name)
                    || aliases.len() > 16
                    || aliases.iter().any(|a| a.trim().is_empty() || a.len() > 128)
                {
                    return Err("invalid search alias or unknown tool");
                }
            }
            for name in &route.names {
                let full = format!("{alias}.{name}");
                if !valid_name(name) || !valid_name(&full) || !known.insert(full) {
                    return Err("invalid or duplicate tool name");
                }
            }
        }
        let mut grants = BTreeMap::<Principal, Grants>::new();
        for role in roles {
            if role
                .allow
                .iter()
                .chain(&role.deny)
                .any(|n| !known.contains(n))
            {
                return Err("role references an unknown tool");
            }
            for member in role.members {
                if member.issuer.trim().is_empty() || member.subject.trim().is_empty() {
                    return Err("empty member identity");
                }
                let entry = grants.entry(member).or_default();
                entry.allow.extend(role.allow.iter().cloned());
                entry.deny.extend(role.deny.iter().cloned());
            }
        }
        Ok(Self {
            revision,
            routes,
            grants,
        })
    }

    fn allowed(&self, user: &Principal, full: &str) -> bool {
        self.grants
            .get(user)
            .is_some_and(|g| g.allow.contains(full) && !g.deny.contains(full))
    }

    fn resolve(&self, user: &Principal, full: &str) -> Option<(&Route, String)> {
        if !self.allowed(user, full) {
            return None;
        }
        let (alias, name) = full.split_once('.')?;
        let route = self.routes.get(alias)?;
        (route.enabled && route.names.contains(name) && route.backend.exposes(name))
            .then(|| (route, name.to_owned()))
    }
}

/// One immutable routing/authorization generation per decision. A single writer
/// installs validated plans. Never hold a reload lock across an upstream await.
pub struct Runtime(ArcSwap<Plan>);

impl Runtime {
    pub fn new(plan: Plan) -> Self {
        Self(ArcSwap::from_pointee(plan))
    }
    pub fn install(&self, plan: Plan) {
        self.0.store(Arc::new(plan));
    }
    pub fn revision(&self) -> u64 {
        self.0.load().revision
    }

    /// Include configured names for denied requests without logging caller-chosen strings.
    pub fn known_tool(&self, revision: u64, full: &str) -> bool {
        let plan = self.0.load();
        plan.revision == revision
            && full.split_once('.').is_some_and(|(alias, name)| {
                plan.routes
                    .get(alias)
                    .is_some_and(|route| route.names.contains(name))
            })
    }

    pub fn list(&self, user: &Principal) -> Vec<Tool> {
        let plan = self.0.load();
        let mut out = vec![];
        for (alias, route) in &plan.routes {
            if !route.enabled {
                continue;
            }
            for mut tool in route.backend.tools() {
                let full = format!("{alias}.{}", tool.name);
                if route.names.contains(tool.name.as_ref()) && plan.allowed(user, &full) {
                    let meta = tool.meta.get_or_insert_with(Default::default);
                    meta.0.remove("gatefinch/aliases");
                    if let Some(aliases) = route.aliases.get(tool.name.as_ref()) {
                        meta.0
                            .insert("gatefinch/aliases".into(), serde_json::json!(aliases));
                    }
                    tool.name = full.into();
                    out.push(tool);
                }
            }
        }
        out
    }

    pub async fn call(
        &self,
        user: &Principal,
        name: &str,
        args: JsonObject,
        deadline: Instant,
    ) -> (u64, Outcome) {
        self.call_cancellable(user, name, args, deadline, std::future::pending())
            .await
    }

    pub async fn call_cancellable(
        &self,
        user: &Principal,
        name: &str,
        args: JsonObject,
        deadline: Instant,
        cancelled: impl Future<Output = ()>,
    ) -> (u64, Outcome) {
        let start = Instant::now();
        let plan = self.0.load_full();
        let target = plan.resolve(user, name);
        let end = target
            .as_ref()
            .map_or(deadline, |(r, _)| deadline.min(start + r.timeout));
        let permit = target
            .as_ref()
            .map(|(route, _)| route.capacity.try_acquire());
        let mut out = dispatch_checked(
            || match &permit {
                None => Err(Failure::Denied),
                _ if !Arc::ptr_eq(&plan, &self.0.load()) => Err(Failure::Denied),
                Some(Err(_)) => Err(Failure::RateLimited),
                Some(Ok(_)) => Ok(()),
            },
            end,
            cancelled,
            || async move {
                let (route, original) = target.expect("only authorized targets are dispatched");
                let result = route.backend.call(&original, args, end).await?;
                if !result.is_error.unwrap_or(false)
                    && serde_json::to_vec(&result)
                        .map_or(true, |bytes| bytes.len() > route.max_bytes)
                {
                    return Ok(CallToolResult::structured_error(
                        serde_json::json!({"code":"output_limit"}),
                    ));
                }
                Ok(result)
            },
        )
        .await;
        out.audit.elapsed_ms = start.elapsed().as_millis();
        (plan.revision, out)
    }
}
