//! One live process owns each rotating grant. The lock file contains no data.
use super::Error;
use std::{
    fs::File,
    sync::{Arc, Weak},
};
use tokio::sync::Mutex;

pub(super) struct Lease {
    pub key: String,
    _lock: File,
}

#[derive(Clone)]
pub(super) struct ProfileKey {
    key: Option<String>,
    // Keep ownership across an explicit account switch in the same Sidecar.
    live: Arc<Mutex<Weak<Lease>>>,
}

impl ProfileKey {
    pub fn new(resource: &str, memory: bool, profile: Option<&str>) -> Result<Self, &'static str> {
        let key = match profile {
            Some(label) => {
                if memory
                    || !(1..=64).contains(&label.len())
                    || !label
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_'))
                {
                    return Err(
                        "use a 1-64 character profile with letters, digits, - or _, without --session-only",
                    );
                }
                Some(super::challenge(&format!("{resource}\0{label}")))
            }
            // Preserve the existing Keychain / Secret Service item name.
            None => (!memory).then(|| super::challenge(resource)),
        };
        Ok(Self {
            key,
            live: Arc::default(),
        })
    }

    pub async fn claim(&self) -> Result<Option<Arc<Lease>>, Error> {
        let Some(key) = self.key.clone() else {
            return Ok(None);
        };
        let mut live = self.live.lock().await;
        if let Some(owner) = live.upgrade() {
            return Ok(Some(owner));
        }
        let lease = tokio::task::spawn_blocking(move || {
            let home = std::env::home_dir()
                .filter(|p| p.is_absolute())
                .ok_or(Error::Vault)?;
            acquire(&home, key).map(Arc::new)
        })
        .await
        .map_err(|_| Error::Vault)??;
        *live = Arc::downgrade(&lease);
        Ok(Some(lease))
    }
}

#[cfg(unix)]
fn acquire(home: &std::path::Path, key: String) -> Result<Lease, Error> {
    use std::{
        fs::{self, OpenOptions, TryLockError},
        io::ErrorKind,
        os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt},
    };
    let dir = home.join(".gatefinch-sidecar");
    let uid = home.metadata().map_err(|_| Error::Vault)?.uid();
    match fs::DirBuilder::new().mode(0o700).create(&dir) {
        Ok(()) => (),
        Err(e) if e.kind() == ErrorKind::AlreadyExists => (),
        Err(_) => return Err(Error::Vault),
    }
    let meta = dir.symlink_metadata().map_err(|_| Error::Vault)?;
    if !meta.is_dir() || meta.uid() != uid || meta.mode() & 0o077 != 0 {
        return Err(Error::Vault);
    }
    // Never remove the file on release. Concurrent openers must lock the same inode.
    let file = OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(dir.join(format!("{key}.lock")))
        .map_err(|_| Error::Vault)?;
    let meta = file.metadata().map_err(|_| Error::Vault)?;
    if !meta.is_file()
        || meta.uid() != uid
        || meta.mode() & 0o077 != 0
        || meta.nlink() != 1
        || meta.len() != 0
    {
        return Err(Error::Vault);
    }
    file.try_lock().map_err(|err| match err {
        TryLockError::WouldBlock => Error::InUse,
        TryLockError::Error(_) => Error::Vault,
    })?;
    Ok(Lease { key, _lock: file })
}

#[cfg(not(unix))]
fn acquire(_: &std::path::Path, _: String) -> Result<Lease, Error> {
    Err(Error::Vault)
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    #[test]
    fn private_empty_locks_are_exclusive_and_reusable() {
        let dir = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        std::fs::create_dir(&dir).unwrap();
        let claim = |name: &str| acquire(&dir, name.to_string());
        let owner = claim("one").ok().unwrap();
        assert!(matches!(claim("one"), Err(Error::InUse)));
        assert!(claim("two").is_ok());
        drop(owner);
        assert!(claim("one").is_ok());
        let locks = dir.join(".gatefinch-sidecar");
        assert_eq!(locks.join("one.lock").metadata().unwrap().len(), 0);
        symlink(locks.join("one.lock"), locks.join("link.lock")).unwrap();
        assert!(matches!(claim("link"), Err(Error::Vault)));
        std::fs::remove_dir_all(dir).unwrap();
    }
}
