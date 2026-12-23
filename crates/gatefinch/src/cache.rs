//! One Redis database per source. No raw command or glob interface.
use crate::common::*;
use async_trait::async_trait;
use gatefinch_core::{dispatch::TransportFailure, runtime::Backend};
use redis::aio::MultiplexedConnection;
use rmcp::model::{CallToolResult, JsonObject, Tool};
use serde_json::json;
use std::sync::Arc;
use tokio::sync::Mutex;

pub struct Cache {
    client: redis::Client,
    connection: Mutex<Option<Arc<MultiplexedConnection>>>,
    prefix: String,
    write: bool,
}

impl Cache {
    pub fn new(raw: &str, prefix: String, write: bool) -> Result<Self, ConfigError> {
        let url = parse_url(raw, &["redis", "rediss"])?;
        if !local(&url) && url.scheme() != "rediss" {
            return Err("remote Redis requires rediss");
        }
        if prefix.is_empty() || prefix.len() > 256 {
            return Err("Redis requires a key prefix");
        }
        let client = redis::Client::open(raw).map_err(|_| "invalid Redis endpoint")?;
        Ok(Self {
            client,
            connection: Mutex::new(None),
            prefix,
            write,
        })
    }

    fn command(&self, name: &str, args: &JsonObject) -> Option<redis::Cmd> {
        let key = field(args, "key")?;
        if key.len() > 512 || !key.starts_with(&self.prefix) || key.len() == self.prefix.len() {
            return None;
        }
        let mut cmd = match name {
            "get" if args.len() == 1 => redis::cmd("GETRANGE"),
            "ttl" if args.len() == 1 => redis::cmd("TTL"),
            "delete" if self.write && args.len() == 1 => redis::cmd("DEL"),
            "set" if self.write && args.len() == 3 => redis::cmd("SET"),
            _ => return None,
        };
        cmd.arg(key);
        match name {
            "get" => {
                cmd.arg(0).arg(4096);
            }
            "set" => {
                let ttl = args.get("ttl_seconds")?.as_u64()?;
                let value = field(args, "value")?;
                if !(1..=604800).contains(&ttl) || value.len() > 4096 {
                    return None;
                }
                cmd.arg(value).arg("EX").arg(ttl);
            }
            _ => {}
        }
        Some(cmd)
    }
}

#[async_trait]
impl Backend for Cache {
    fn tools(&self) -> Vec<Tool> {
        let key = json!({"type":"string","description":format!("Full key starting with {}",self.prefix),"maxLength":512});
        let mut tools = vec![
            tool(
                "get",
                "Read up to 4096 bytes of a UTF-8 string.",
                json!({"key":key}),
                &["key"],
                false,
            ),
            tool(
                "ttl",
                "Seconds remaining, -1 persistent, -2 absent.",
                json!({"key":key}),
                &["key"],
                false,
            ),
        ];
        if self.write {
            tools.push(tool("set","Set or overwrite one UTF-8 string with expiry.",json!({
                "key":key,"value":{"type":"string","maxLength":4096},"ttl_seconds":{"type":"integer","minimum":1,"maximum":604800}
            }), &["key","value","ttl_seconds"],true));
            tools.push(tool(
                "delete",
                "Delete one exact key.",
                json!({"key":key}),
                &["key"],
                true,
            ));
        }
        tools
    }

    async fn call(
        &self,
        name: &str,
        args: JsonObject,
        _deadline: tokio::time::Instant,
    ) -> Result<CallToolResult, TransportFailure> {
        let Some(cmd) = self.command(name, &args) else {
            return Ok(error("invalid_arguments"));
        };
        let conn = {
            let mut slot = self.connection.lock().await;
            if let Some(existing) = slot.as_ref() {
                existing.clone()
            } else {
                let Ok(opened) = self.client.get_multiplexed_async_connection().await else {
                    return Ok(error("unavailable"));
                };
                slot.insert(Arc::new(opened)).clone()
            }
        };
        let key = field(&args, "key").unwrap();
        match Self::execute((*conn).clone(), cmd, name, key).await {
            Ok(body) => Ok(body),
            Err(e) => {
                if e.is_unrecoverable_error() {
                    let mut slot = self.connection.lock().await;
                    if slot.as_ref().is_some_and(|old| Arc::ptr_eq(old, &conn)) {
                        *slot = None;
                    }
                }
                match e.code() {
                    Some("WRONGTYPE") => Ok(error("invalid_arguments")),
                    Some("NOPERM" | "NOAUTH") => Ok(error("permission_denied")),
                    _ => Err(TransportFailure),
                }
            }
        }
    }
}
impl Cache {
    async fn execute(
        mut conn: MultiplexedConnection,
        cmd: redis::Cmd,
        name: &str,
        key: &str,
    ) -> redis::RedisResult<CallToolResult> {
        let body = match name {
            "get" => {
                let (ttl, mut bytes): (i64, Vec<u8>) = redis::pipe()
                    .cmd("TTL")
                    .arg(key)
                    .add_command(cmd)
                    .query_async(&mut conn)
                    .await?;
                if ttl == -2 {
                    return Ok(error("not_found"));
                }
                let truncated = bytes.len() > 4096;
                bytes.truncate(4096);
                json!({"value":String::from_utf8_lossy(&bytes),"truncated":truncated,"ttl_seconds":ttl})
            }
            "set" => {
                cmd.query_async::<()>(&mut conn).await?;
                json!({"stored":true})
            }
            "delete" => {
                json!({"deleted":cmd.query_async::<i64>(&mut conn).await?})
            }
            _ => {
                json!({"ttl_seconds":cmd.query_async::<i64>(&mut conn).await?})
            }
        };
        Ok(CallToolResult::structured(body))
    }
}
