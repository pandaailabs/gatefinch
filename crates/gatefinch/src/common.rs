use rmcp::model::{CallToolResult, JsonObject, Tool, ToolAnnotations};
use serde_json::{Value, json};
use url::Url;

pub type ConfigError = &'static str;

pub fn tool(
    name: &'static str,
    description: &str,
    properties: Value,
    required: &[&str],
    write: bool,
) -> Tool {
    let schema = json!({"type":"object","properties":properties,"required":required,"additionalProperties":false});
    Tool::new(
        name,
        description.to_owned(),
        schema.as_object().unwrap().clone(),
    )
    .with_annotations(ToolAnnotations::new().read_only(!write).destructive(write))
}
pub fn error(code: &str) -> CallToolResult {
    CallToolResult::structured_error(json!({"error_type":code}))
}

pub fn field<'a>(args: &'a JsonObject, name: &str) -> Option<&'a str> {
    args.get(name)?.as_str()
}

pub fn local(url: &Url) -> bool {
    match url.host() {
        Some(url::Host::Ipv4(addr)) => addr.is_loopback(),
        Some(url::Host::Ipv6(addr)) => addr.is_loopback(),
        Some(url::Host::Domain("localhost")) => true,
        Some(url::Host::Domain(host)) => host
            .parse::<std::net::IpAddr>()
            .is_ok_and(|a| a.is_loopback()),
        _ => false,
    }
}

/// For clients bound to one endpoint. A loopback tenant, log backend or MCP
/// server belongs to this host, even when a process-wide proxy is configured.
pub fn endpoint_client(url: &Url) -> reqwest::ClientBuilder {
    let client = reqwest::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .connect_timeout(std::time::Duration::from_secs(3));
    if local(url) {
        client.no_proxy()
    } else {
        client
    }
}

pub fn parse_url(raw: &str, schemes: &[&str]) -> Result<Url, ConfigError> {
    let url = Url::parse(raw).map_err(|_| "invalid endpoint")?;
    if !schemes.contains(&url.scheme())
        || url.host().is_none()
        || url.query().is_some()
        || url.fragment().is_some()
    {
        return Err("unsupported endpoint or URL options");
    }
    Ok(url)
}

/// Freeze static schemas once. Dynamic HTTP sources supply their own directory.
pub struct Builtin {
    adapter: std::sync::Arc<dyn gatefinch_core::runtime::Backend>,
    tools: Vec<Tool>,
}
impl Builtin {
    pub fn new(adapter: std::sync::Arc<dyn gatefinch_core::runtime::Backend>) -> Self {
        Self {
            tools: adapter.tools(),
            adapter,
        }
    }
}
#[async_trait::async_trait]
impl gatefinch_core::runtime::Backend for Builtin {
    fn tools(&self) -> Vec<Tool> {
        self.tools.clone()
    }
    fn exposes(&self, name: &str) -> bool {
        self.tools.iter().any(|t| t.name == name)
    }
    async fn call(
        &self,
        name: &str,
        args: JsonObject,
        deadline: tokio::time::Instant,
    ) -> Result<CallToolResult, gatefinch_core::dispatch::TransportFailure> {
        self.adapter.call(name, args, deadline).await
    }
}
