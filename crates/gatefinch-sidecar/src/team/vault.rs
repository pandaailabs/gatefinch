//! Persist only the rotating refresh credential, never the access token.
use super::{Error, Saved, lease::Lease};
use std::sync::Arc;
use std::time::Duration;
use tokio::time::timeout;

#[derive(Clone)]
pub(super) struct Vault(pub Option<Arc<Lease>>);

impl Vault {
    pub async fn load(&self) -> Result<Option<Saved>, Error> {
        let Some(key) = self.0.clone() else {
            return Ok(None);
        };
        let value = timeout(Duration::from_secs(15), platform::load(key))
            .await
            .map_err(|_| Error::Vault)??;
        value
            .map(|v| serde_json::from_slice(&v).map_err(|_| Error::Vault))
            .transpose()
    }
    pub async fn store(&self, value: Option<&Saved>) -> Result<(), Error> {
        let Some(key) = self.0.clone() else {
            return Ok(());
        };
        let bytes = value
            .map(serde_json::to_vec)
            .transpose()
            .map_err(|_| Error::Vault)?;
        timeout(Duration::from_secs(15), platform::store(key, bytes))
            .await
            .map_err(|_| Error::Vault)?
    }
}

#[cfg(target_os = "macos")]
mod platform {
    use super::{Arc, Error, Lease};
    use security_framework::passwords::{
        delete_generic_password, get_generic_password, set_generic_password,
    };
    const SERVICE: &str = "Gatefinch Sidecar";
    const ABSENT: i32 = -25300;
    pub async fn load(key: Arc<Lease>) -> Result<Option<Vec<u8>>, Error> {
        tokio::task::spawn_blocking(move || match get_generic_password(SERVICE, &key.key) {
            Ok(value) => Ok(Some(value)),
            Err(e) if e.code() == ABSENT => Ok(None),
            Err(_) => Err(Error::Vault),
        })
        .await
        .map_err(|_| Error::Vault)?
    }
    pub async fn store(key: Arc<Lease>, value: Option<Vec<u8>>) -> Result<(), Error> {
        tokio::task::spawn_blocking(move || match value {
            Some(bytes) => {
                set_generic_password(SERVICE, &key.key, &bytes).map_err(|_| Error::Vault)
            }
            None => match delete_generic_password(SERVICE, &key.key) {
                Ok(()) => Ok(()),
                Err(e) if e.code() == ABSENT => Ok(()),
                Err(_) => Err(Error::Vault),
            },
        })
        .await
        .map_err(|_| Error::Vault)?
    }
}

#[cfg(target_os = "linux")]
mod platform {
    use super::{Arc, Error, Lease};
    use std::process::Stdio;
    use tokio::{io::AsyncWriteExt, process::Command};
    async fn invoke(op: &str, key: &str, value: Option<Vec<u8>>) -> Result<Option<Vec<u8>>, Error> {
        let mut cmd = Command::new("secret-tool");
        cmd.arg(op);
        if op == "store" {
            cmd.arg("--label=Gatefinch Sidecar");
        }
        let mut child = cmd
            .args(["application", "gatefinch-sidecar", "profile", key])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .kill_on_drop(true)
            .spawn()
            .map_err(|_| Error::Vault)?;
        if let Some(bytes) = value {
            child
                .stdin
                .take()
                .ok_or(Error::Vault)?
                .write_all(&bytes)
                .await
                .map_err(|_| Error::Vault)?;
        }
        let result = child.wait_with_output().await.map_err(|_| Error::Vault)?;
        if result.status.success() {
            return Ok(Some(result.stdout));
        }
        if op != "store" && result.status.code() == Some(1) && result.stderr.is_empty() {
            return Ok(None);
        }
        Err(Error::Vault)
    }
    pub async fn load(key: Arc<Lease>) -> Result<Option<Vec<u8>>, Error> {
        invoke("lookup", &key.key, None).await
    }
    pub async fn store(key: Arc<Lease>, value: Option<Vec<u8>>) -> Result<(), Error> {
        invoke(
            if value.is_some() { "store" } else { "clear" },
            &key.key,
            value,
        )
        .await
        .map(|_| ())
    }
}

#[cfg(not(any(target_os = "macos", target_os = "linux")))]
mod platform {
    use super::{Arc, Error, Lease};
    pub async fn load(_: Arc<Lease>) -> Result<Option<Vec<u8>>, Error> {
        Err(Error::Vault)
    }
    pub async fn store(_: Arc<Lease>, _: Option<Vec<u8>>) -> Result<(), Error> {
        Err(Error::Vault)
    }
}
