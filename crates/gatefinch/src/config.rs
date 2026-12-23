use crate::identity::Team;
use crate::{
    cache::Cache,
    common::ConfigError,
    database::{Database, Table},
    logs::Logs,
    remote::Remote,
};
use gatefinch_core::runtime::{Backend, Plan, Role, Route, Runtime};
use serde::Deserialize;
use std::{
    collections::{BTreeMap, BTreeSet},
    path::PathBuf,
    sync::Arc,
    time::Duration,
};
use tokio::sync::{Semaphore, watch};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Config {
    version: u32,
    team: Option<Team>,
    sources: BTreeMap<String, Source>,
    roles: BTreeMap<String, Role>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Source {
    enabled: Option<bool>,
    backend: Spec,
    #[serde(default)]
    aliases: BTreeMap<String, Vec<String>>,
    timeout_ms: Option<u64>,
    max_bytes: Option<usize>,
    concurrency: Option<usize>,
}

#[derive(Clone, Copy, Default, Deserialize, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Environment {
    Development,
    Test,
    Staging,
    #[default]
    Production,
}

#[derive(Clone, Deserialize, PartialEq)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Spec {
    Redis {
        url_env: String,
        prefix: String,
        #[serde(default)]
        environment: Environment,
        #[serde(default)]
        write: bool,
    },
    Mysql {
        url_env: String,
        tables: BTreeMap<String, Table>,
        #[serde(default)]
        environment: Environment,
        #[serde(default)]
        write: bool,
    },
    LogSearch(crate::log_search::Options),
    Logs {
        path_env: String,
    },
    Mcp {
        url: String,
        bearer_env: Option<String>,
        tools: Vec<String>,
    },
}

pub(crate) fn secret(name: &str) -> Result<String, ConfigError> {
    if name.is_empty() || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
        return Err("invalid environment variable name");
    }
    std::env::var(name)
        .ok()
        .filter(|s| !s.trim().is_empty())
        .ok_or("missing or empty credential reference")
}

#[derive(Clone)]
struct Registered {
    enabled: bool,
    spec: Spec,
    backend: Arc<dyn Backend>,
    names: BTreeSet<String>,
    concurrency: usize,
    capacity: Arc<Semaphore>,
}

impl Spec {
    fn build(
        &self,
        workers: &mut Vec<Arc<Remote>>,
        enabled: bool,
        concurrency: usize,
    ) -> Result<Registered, ConfigError> {
        let capacity = Arc::new(Semaphore::new(concurrency));
        let backend: Arc<dyn Backend> = match self {
            Self::Redis {
                environment: Environment::Production,
                write: true,
                ..
            }
            | Self::Mysql {
                environment: Environment::Production,
                write: true,
                ..
            } => return Err("production data sources are read-only"),
            Self::Redis {
                url_env,
                prefix,
                write,
                ..
            } => Arc::new(Cache::new(&secret(url_env)?, prefix.clone(), *write)?),
            Self::Mysql {
                url_env,
                tables,
                write,
                ..
            } => Arc::new(Database::new(&secret(url_env)?, tables.clone(), *write)?),
            Self::LogSearch(options) => Arc::new(options.connect()?),
            Self::Logs { path_env } => Arc::new(Logs::new(secret(path_env)?.into())?),
            Self::Mcp {
                url,
                bearer_env,
                tools,
            } => {
                let names: BTreeSet<String> = tools.iter().cloned().collect();
                if names.len() != tools.len() {
                    return Err("duplicate MCP tool");
                }
                let auth = bearer_env.as_deref().map(secret).transpose()?;
                let remote = Arc::new(Remote::new(url, auth, names.clone())?);
                if enabled {
                    workers.push(remote.clone());
                }
                return Ok(Registered {
                    enabled,
                    spec: self.clone(),
                    backend: remote,
                    names,
                    concurrency,
                    capacity,
                });
            }
        };
        let backend = Arc::new(crate::common::Builtin::new(backend));
        // Role references stay valid while writes are switched off. Resolution
        // still requires a live tool exported by the current backend.
        let mut names: BTreeSet<_> = backend
            .tools()
            .into_iter()
            .map(|t| t.name.into_owned())
            .collect();
        let operations: &[&str] = match self {
            Self::Redis { .. } => &["set", "delete"],
            Self::Mysql { .. } => &["insert", "update", "delete"],
            _ => &[],
        };
        names.extend(operations.iter().map(|s| s.to_string()));
        Ok(Registered {
            enabled,
            spec: self.clone(),
            backend,
            names,
            concurrency,
            capacity,
        })
    }
}

#[derive(Default)]
pub struct Loader {
    team: Option<Team>,
    previous: BTreeMap<String, Registered>,
    revision: u64,
}
impl Loader {
    pub fn team(&self) -> Option<&Team> {
        self.team.as_ref()
    }
    pub fn check(self, text: &str) -> Result<(), ConfigError> {
        let mut loader = self;
        loader.prepare(text, None).map(|_| ())
    }
    fn prepare(
        &mut self,
        text: &str,
        expect_team: Option<bool>,
    ) -> Result<(Plan, Vec<Arc<Remote>>), ConfigError> {
        let config: Config =
            yaml_serde::from_str(text).map_err(|_| "invalid YAML or unknown field")?;
        if expect_team.is_some_and(|team| team != config.team.is_some()) {
            return Err("team settings and --team-http must be used together");
        }
        if config.version != 1 {
            return Err("unsupported config version");
        }
        if self.revision != 0 && config.team != self.team {
            return Err("identity settings changed, restart required");
        }
        if let Some(team) = &config.team {
            team.validate()?;
            secret(&team.client_secret_env)?;
            let issuer = team.oidc.issuer();
            if config
                .roles
                .values()
                .flat_map(|r| &r.members)
                .any(|m| m.issuer != issuer)
            {
                return Err("role issuer differs from configured provider");
            }
        }
        let mut next = BTreeMap::new();
        let mut routes = BTreeMap::new();
        let mut workers = vec![];
        for (alias, source) in config.sources {
            let enabled = source.enabled.unwrap_or(true);
            let ms = source.timeout_ms.unwrap_or(10000);
            let max_bytes = source.max_bytes.unwrap_or(16384);
            let concurrency = source.concurrency.unwrap_or(8);
            if !(1..=120000).contains(&ms)
                || !(1024..=1048576).contains(&max_bytes)
                || !(1..=128).contains(&concurrency)
            {
                return Err("limit outside supported range");
            }
            let item = match self
                .previous
                .get(&alias)
                .filter(|old| old.spec == source.backend && old.enabled == enabled)
            {
                Some(old) => {
                    let mut item = old.clone();
                    if item.concurrency != concurrency {
                        item.concurrency = concurrency;
                        item.capacity = Arc::new(Semaphore::new(concurrency));
                    }
                    item
                }
                None => source.backend.build(&mut workers, enabled, concurrency)?,
            };
            routes.insert(
                alias.clone(),
                Route {
                    enabled,
                    backend: item.backend.clone(),
                    aliases: source.aliases,
                    names: item.names.clone(),
                    timeout: Duration::from_millis(ms),
                    max_bytes,
                    capacity: item.capacity.clone(),
                },
            );
            next.insert(alias, item);
        }
        let plan = Plan::compile(
            self.revision + 1,
            routes,
            config.roles.into_values().collect(),
        )?;
        self.team = config.team;
        self.previous = next;
        self.revision += 1;
        Ok((plan, workers))
    }
    pub fn start(
        &mut self,
        team: bool,
        text: &str,
        changes: &watch::Sender<u64>,
    ) -> Result<Arc<Runtime>, ConfigError> {
        let (plan, workers) = self.prepare(text, Some(team))?;
        let runtime = Arc::new(Runtime::new(plan));
        for remote in workers {
            remote.start(changes.clone());
        }
        Ok(runtime)
    }
    pub fn reload(
        &mut self,
        text: &str,
        runtime: &Runtime,
        changes: &watch::Sender<u64>,
    ) -> Result<(), ConfigError> {
        let (plan, workers) = self.prepare(text, None)?;
        runtime.install(plan);
        for remote in workers {
            remote.start(changes.clone());
        }
        changes.send_modify(|n| *n += 1);
        Ok(())
    }

    pub async fn watch(
        mut self,
        path: PathBuf,
        mut last: String,
        runtime: Arc<Runtime>,
        changes: watch::Sender<u64>,
    ) {
        let mut unreadable = false;
        loop {
            tokio::time::sleep(Duration::from_millis(500)).await;
            let Ok(text) = tokio::fs::read_to_string(&path).await else {
                if !unreadable {
                    eprintln!(
                        "config unreadable, retaining revision {}",
                        runtime.revision()
                    );
                }
                unreadable = true;
                continue;
            };
            unreadable = false;
            if text == last {
                continue;
            }
            match self.reload(&text, &runtime, &changes) {
                Ok(()) => eprintln!("installed revision {}", runtime.revision()),
                Err(reason) => eprintln!(
                    "reload rejected ({reason}), retaining revision {}",
                    runtime.revision()
                ),
            }
            last = text;
        }
    }
}
