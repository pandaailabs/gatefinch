//! Compose passes paths as individual arguments. Never evaluate them in a shell.
use crate::Result;
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    io::{self, BufRead, Read, Write},
    time::Duration,
};

pub fn config(fmt: &str, args: &[String]) -> Result {
    let [docker, endpoint, project, path] = args else {
        return Err("expected Docker path, socket, project and Compose file".into());
    };
    if !project
        .strip_prefix("gatefinch-demo-")
        .is_some_and(|n| !n.is_empty() && n.bytes().all(|c| c.is_ascii_digit()))
    {
        return Err("invalid demo project name".into());
    }
    let args = json!([
        "--host",
        endpoint,
        "compose",
        "-p",
        project,
        "-f",
        path,
        "--env-file",
        "/dev/null",
        "exec",
        "-T",
        "gateway",
        "gatefinch-sidecar",
        "--demo",
        "/tmp/demo"
    ]);
    let command = json!(docker);
    match fmt {
        "json" => println!(
            "{}",
            json!({"mcpServers":{(project):{"command":command,"args":args}}})
        ),
        "--codex" => println!("[mcp_servers.{project}]\ncommand = {command}\nargs = {args}"),
        "--codex-cli" => {
            println!("mcp_servers.{project}={{command={command},args={args},required=true}}")
        }
        _ => return Err("unknown configuration format".into()),
    }
    Ok(())
}

fn request(method: &str, params: Value, id: u32) -> Result<Value> {
    let mut msg = json!({"jsonrpc":"2.0","method":method,"params":params});
    if id != 0 {
        msg["id"] = id.into();
    }
    writeln!(io::stdout(), "{msg}")?;
    io::stdout().flush()?;
    if id == 0 {
        return Ok(Value::Null);
    }
    let mut input = io::stdin().lock();
    loop {
        let mut line = Vec::new();
        let bytes = input.by_ref().take(65537).read_until(b'\n', &mut line)?;
        if !(1..=65536).contains(&bytes) {
            return Err("Sidecar closed or returned an oversized response".into());
        }
        let mut reply: Value =
            serde_json::from_slice(&line).map_err(|_| "invalid Sidecar response")?;
        if reply["jsonrpc"] != "2.0" {
            return Err("invalid JSON-RPC version".into());
        }
        if reply.get("id").is_none()
            && reply["method"]
                .as_str()
                .is_some_and(|m| m.starts_with("notifications/"))
        {
            continue;
        }
        if reply["id"] != id
            || reply.get("error").is_some()
            || !reply["result"].is_object()
            || reply["result"]["isError"] == true
        {
            return Err("Sidecar protocol failure".into());
        }
        return Ok(reply["result"].take());
    }
}

fn names(values: &Value) -> Result<BTreeSet<&str>> {
    let items = values.as_array().ok_or("missing tool list")?;
    let mut result = BTreeSet::new();
    for item in items {
        if !result.insert(item["name"].as_str().ok_or("missing tool name")?) {
            return Err("duplicate tool".into());
        }
    }
    Ok(result)
}

// The launcher bounds both ends of this protocol exchange with timeout.
pub fn check() -> Result {
    let version = "2025-06-18";
    let init = request(
        "initialize",
        json!({"protocolVersion":version,"capabilities":{},
        "clientInfo":{"name":"gatefinch-demo-check","version":"1"}}),
        1,
    )?;
    if init["protocolVersion"] != version {
        return Err("unexpected MCP version".into());
    }
    request("notifications/initialized", json!({}), 0)?;
    let tools = request("tools/list", json!({}), 2)?;
    if names(&tools["tools"])?
        != BTreeSet::from([
            "status",
            "doctor",
            "open_login",
            "search_capabilities",
            "run",
        ])
    {
        return Err("expected the five Sidecar tools".into());
    }
    let mut subject = None;
    for attempt in 0..12 {
        if attempt > 0 {
            std::thread::sleep(Duration::from_secs(1));
        }
        let call = |tool: &str, id| request("tools/call", json!({"name":tool,"arguments":{}}), id);
        let info = call("doctor", 3 + 2 * attempt)?;
        let doctor = &info["structuredContent"];
        let current = doctor["session"]["subject"]
            .as_str()
            .ok_or("select a demo account")?;
        let expected = match current {
            "developer" => BTreeSet::from(["issues.get", "builds.get"]),
            "guest" => BTreeSet::from(["issues.get"]),
            _ => return Err("unexpected demo account".into()),
        };
        if subject.get_or_insert_with(|| current.to_owned()) != current {
            return Err("demo account changed during check".into());
        }
        let search = call("search_capabilities", 4 + 2 * attempt)?;
        let result = &search["structuredContent"];
        let visible = names(&result["matches"])?;
        if !visible.is_subset(&expected) {
            return Err("unexpected demo tools".into());
        }
        if visible == expected
            && doctor["visible_tools"] == visible.len()
            && result["total"] == visible.len()
        {
            eprintln!(
                "Ready: {current}, five Sidecar tools, {} authorized business tools.",
                visible.len()
            );
            return Ok(());
        }
    }
    Err("demo directory not ready".into())
}
