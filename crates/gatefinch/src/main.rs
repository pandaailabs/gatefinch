mod demo;
mod handler;
mod http_service;
mod team;
use gatefinch::config::Loader;
use gatefinch_core::runtime::Principal;
use handler::Gateway;
use rmcp::{ServiceExt, transport::stdio};
use std::path::PathBuf;
use tokio::sync::watch;

const USAGE: &str =
    "usage: gatefinch CONFIG.yaml [--check | --team-http PORT | --demo-http PORT NEW_DIRECTORY]";

#[tokio::main]
async fn main() -> Result<(), &'static str> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    if matches!(args.as_slice(),[flag] if flag=="--version" || flag=="-V") {
        println!("{} {}", env!("CARGO_PKG_NAME"), env!("CARGO_PKG_VERSION"));
        return Ok(());
    }
    let path = PathBuf::from(args.first().ok_or(USAGE)?);
    let text = tokio::fs::read_to_string(&path)
        .await
        .map_err(|_| "config unreadable")?;
    let mut loader = Loader::default();
    let mut team_port = None;
    let demo = match &args[1..] {
        [] => None,
        [flag] if flag == "--check" => {
            loader.check(&text)?;
            eprintln!("configuration valid");
            return Ok(());
        }
        [flag, port] if flag == "--team-http" => {
            team_port = Some(
                port.to_str()
                    .ok_or(USAGE)?
                    .parse::<u16>()
                    .map_err(|_| USAGE)?,
            );
            None
        }
        [flag, port, dir] if flag == "--demo-http" => Some((
            port.to_str()
                .ok_or(USAGE)?
                .parse::<u16>()
                .map_err(|_| USAGE)?,
            PathBuf::from(dir),
        )),
        _ => return Err(USAGE),
    };
    let (changes, events) = watch::channel(0);
    let runtime = loader.start(team_port.is_some(), &text, &changes)?;
    let trust = loader.team().cloned();
    let gateway = Gateway::new(runtime.clone(), events);
    tokio::spawn(loader.watch(path, text, runtime, changes));
    if let (Some(config), Some(port)) = (trust, team_port) {
        return team::serve(gateway, config, port).await;
    }
    if let Some((port, dir)) = demo {
        return demo::serve(gateway, port, &dir).await;
    }
    gateway
        .bind(Principal {
            issuer: "local".into(),
            subject: "local".into(),
        })
        .serve(stdio())
        .await
        .map_err(|_| "MCP initialization failed")?
        .waiting()
        .await
        .map_err(|_| "MCP session failed")?;
    Ok(())
}
