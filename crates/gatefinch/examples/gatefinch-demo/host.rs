//! Run both synthetic services on ephemeral loopback ports beside a real Gateway.
use crate::{Result, upstream::Service};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{collections::BTreeMap, env, fs, time::Duration};
use tokio::{process::Command, time::sleep};

#[derive(Deserialize, Serialize)]
struct Demo {
    version: u32,
    sources: BTreeMap<String, Source>,
    roles: BTreeMap<String, Value>,
}

#[derive(Deserialize, Serialize)]
struct Source {
    backend: Backend,
    aliases: BTreeMap<String, Vec<String>>,
}

#[derive(Deserialize, Serialize)]
struct Backend {
    kind: String,
    url: String,
    tools: Vec<String>,
}

async fn shutdown() -> Result {
    #[cfg(unix)]
    {
        use tokio::signal::unix::{SignalKind, signal};
        let mut term = signal(SignalKind::terminate())?;
        tokio::select! {
            _ = term.recv()=>{},
            event = tokio::signal::ctrl_c()=>event?,
        }
    }
    #[cfg(not(unix))]
    tokio::signal::ctrl_c().await?;
    Ok(())
}

pub async fn start(args: &[String]) -> Result {
    let account = match args {
        [] => "developer",
        [flag, name] if flag == "--account" && matches!(name.as_str(), "developer" | "guest") => {
            name
        }
        _ => return Err("usage: gatefinch-demo start [--account developer|guest]".into()),
    };
    let root = tempfile::tempdir()?;
    let session = root.path().join("session");
    let path = root.path().join("demo.json");
    let mut config: Demo =
        yaml_serde::from_str(include_str!("../../../../examples/demo/gateway.yaml"))?;
    let mut servers = tokio::task::JoinSet::new();
    for (kind, source) in &mut config.sources {
        let (port, server) = Service::new(kind)?.listen(0).await?;
        source.backend.url = format!("http://127.0.0.1:{port}/mcp");
        servers.spawn(server);
    }
    fs::write(&path, serde_json::to_vec(&config)?)?;
    let bin = env::current_exe()?
        .parent()
        .and_then(|p| p.parent())
        .ok_or("missing build directory")?
        .to_owned();
    let sidecar = bin.join("gatefinch-sidecar");
    if !sidecar.is_file() {
        return Err("build the workspace binaries first".into());
    }
    let mut gateway = Command::new(bin.join("gatefinch"))
        .arg(path)
        .args(["--demo-http", "0"])
        .arg(&session)
        .kill_on_drop(true)
        .spawn()?;
    let run = async {
        tokio::time::timeout(Duration::from_secs(6), async {
            while !session.join("endpoint").is_file() {
                sleep(Duration::from_millis(40)).await;
            }
        })
        .await
        .map_err(|_| "Gateway startup timed out")?;
        fs::write(session.join("account"), account)?;
        println!(
            "{}",
            json!({"mcpServers":{"gatefinch-demo":{"command":sidecar,"args":["--demo",session]}}})
        );
        std::future::pending::<Result>().await
    };
    let result = tokio::select! {
        result=shutdown()=>result,
        result=run=>result,
        _=servers.join_next()=>Err("demo upstream stopped".into()),
        _=gateway.wait()=>return Err("Gateway stopped".into()),
    };
    gateway.kill().await?;
    result
}
