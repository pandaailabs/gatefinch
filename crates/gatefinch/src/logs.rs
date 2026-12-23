//! One administrator-selected, pre-sanitized log file per source.
use crate::common::*;
use async_trait::async_trait;
use gatefinch_core::{dispatch::TransportFailure, runtime::Backend};
use rmcp::model::{CallToolResult, JsonObject, Tool};
use serde_json::json;
use std::{io::SeekFrom, path::PathBuf};
use tokio::io::{AsyncReadExt, AsyncSeekExt};

pub struct Logs(PathBuf);
const WINDOW: u64 = 65536;

impl Logs {
    pub fn new(path: PathBuf) -> Result<Self, ConfigError> {
        if !path.is_absolute() {
            return Err("logs requires an absolute file path");
        }
        Ok(Self(path))
    }
    async fn tail(&self, limit: usize, filter: &str) -> std::io::Result<CallToolResult> {
        let meta = tokio::fs::symlink_metadata(&self.0).await?;
        if !meta.is_file() {
            return Ok(error("unavailable"));
        }
        let mut file = tokio::fs::File::open(&self.0).await?;
        let start = file.metadata().await?.len().saturating_sub(WINDOW);
        file.seek(SeekFrom::Start(start)).await?;
        let mut data = vec![];
        file.take(WINDOW).read_to_end(&mut data).await?;
        let text = String::from_utf8_lossy(&data);
        let mut iter = text.lines();
        if start > 0 {
            iter.next();
        }
        let mut matches = iter.rev().filter(|line| line.contains(filter));
        let mut truncated = start > 0;
        let mut lines: Vec<_> = matches
            .by_ref()
            .take(limit)
            .map(|line| {
                truncated |= line.chars().count() > 1024;
                line.chars().take(1024).collect::<String>()
            })
            .collect();
        truncated |= matches.next().is_some();
        lines.reverse();
        Ok(CallToolResult::structured(
            json!({"lines":lines,"truncated":truncated}),
        ))
    }
}

#[async_trait]
impl Backend for Logs {
    fn tools(&self) -> Vec<Tool> {
        vec![tool(
            "tail",
            "Read recent lines of a pre-sanitized log. Optional literal substring.",
            json!({
                "contains":{"type":"string","maxLength":256},
                "limit":{"type":"integer","minimum":1,"maximum":50}
            }),
            &[],
            false,
        )]
    }
    async fn call(
        &self,
        name: &str,
        args: JsonObject,
        _deadline: tokio::time::Instant,
    ) -> Result<CallToolResult, TransportFailure> {
        if name != "tail"
            || args
                .keys()
                .any(|k| !matches!(k.as_str(), "contains" | "limit"))
        {
            return Ok(error("invalid_arguments"));
        }
        let limit = args.get("limit").map_or(Some(10), |v| v.as_u64());
        let filter = args.get("contains").map_or(Some(""), |v| v.as_str());
        match (limit, filter) {
            (Some(n @ 1..=50), Some(s)) if s.len() <= 256 => Ok(self
                .tail(n as usize, s)
                .await
                .unwrap_or_else(|_| error("unavailable"))),
            _ => Ok(error("invalid_arguments")),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[tokio::test]
    async fn tail_is_bounded_and_path_cannot_be_supplied_by_caller() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("demo.log");
        std::fs::write(
            &path,
            format!("{}\nWARN a\nINFO b\nWARN c\n", "x".repeat(70000)),
        )
        .unwrap();
        let logs = Logs::new(path).unwrap();
        let args = serde_json::from_value(json!({"limit":1,"contains":"WARN"})).unwrap();
        let out = logs
            .call(
                "tail",
                args,
                tokio::time::Instant::now() + std::time::Duration::from_secs(1),
            )
            .await
            .unwrap()
            .structured_content
            .unwrap();
        assert_eq!(out, json!({"lines":["WARN c"],"truncated":true}));
        let args = serde_json::from_value(json!({"path":"another.log"})).unwrap();
        assert_eq!(
            logs.call(
                "tail",
                args,
                tokio::time::Instant::now() + std::time::Duration::from_secs(1)
            )
            .await
            .unwrap()
            .is_error,
            Some(true)
        );
    }
}
