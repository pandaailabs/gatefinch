//! An isolated demo and test fixture. Neither application links this executable.
mod client;
mod host;
mod upstream;

use std::{env, path::PathBuf};
use upstream::Service;

type Result<T = ()> = std::result::Result<T, Box<dyn std::error::Error>>;

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result {
    let args: Vec<_> = env::args().skip(1).collect();
    let (command, args) = args.split_first().ok_or("missing demo command")?;
    match command.as_str() {
        "--version" if args.is_empty() => {
            println!("gatefinch-demo {}", env!("CARGO_PKG_VERSION"));
            Ok(())
        }
        "start" => host::start(args).await,
        "ready" if args.is_empty() => upstream::ready(port()?),
        "check" if args.is_empty() => client::check(),
        "issues" | "builds" | "extra" => {
            let mut service = Service::new(command)?;
            let mut options = args.iter();
            while let Some(flag) = options.next() {
                match flag.as_str() {
                    "--probes" => service.probes = true,
                    "--events" => {
                        service.events = Some(PathBuf::from(options.next().ok_or("missing file")?))
                    }
                    _ => return Err("unknown demo option".into()),
                }
            }
            let (port, server) = service.listen(port()?).await?;
            println!("{port}");
            server.await??;
            Ok(())
        }
        fmt => client::config(fmt, args),
    }
}

fn port() -> Result<u16> {
    match env::var("GATEFINCH_DEMO_PORT") {
        Err(env::VarError::NotPresent) => Ok(0),
        value => Ok(value?.parse()?),
    }
}
