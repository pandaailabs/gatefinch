//! Startup-only trust configuration, kept outside the hot-reloaded routing plan.
use crate::common::ConfigError;
use serde::Deserialize;
use std::{collections::BTreeMap, path::PathBuf};
use url::Url;

#[derive(Clone, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Team {
    pub public_origin: String,
    pub oidc: Provider,
    pub client_id: String,
    pub client_secret_env: String,
    pub ca_file: Option<PathBuf>,
    pub clients: BTreeMap<String, String>,
    #[serde(default = "default_access")]
    pub access_seconds: u64,
}
fn default_access() -> u64 {
    300
}

#[derive(Clone, Deserialize, PartialEq)]
#[serde(tag = "provider", rename_all = "snake_case", deny_unknown_fields)]
pub enum Provider {
    Google { hosted_domain: String },
    Entra { tenant_id: String },
    Keycloak { issuer: String },
}

pub fn https(raw: &str) -> Result<Url, ConfigError> {
    let url = Url::parse(raw).map_err(|_| "invalid HTTPS URL")?;
    if url.scheme() != "https"
        || url.host().is_none()
        || url.username() != ""
        || url.password().is_some()
        || url.fragment().is_some()
        || url.query().is_some()
    {
        return Err("expected HTTPS URL without credentials, query or fragment");
    }
    Ok(url)
}

impl Provider {
    pub fn issuer(&self) -> String {
        match self {
            Self::Google { .. } => "https://accounts.google.com".into(),
            Self::Entra { tenant_id } => {
                format!("https://login.microsoftonline.com/{tenant_id}/v2.0")
            }
            Self::Keycloak { issuer } => issuer.clone(),
        }
    }
    pub fn admits(&self, hd: Option<&str>, tid: Option<&str>) -> bool {
        match self {
            Self::Google { hosted_domain } => {
                hd.is_some_and(|v| v.eq_ignore_ascii_case(hosted_domain))
            }
            Self::Entra { tenant_id } => tid == Some(tenant_id.as_str()),
            Self::Keycloak { .. } => true, // exact realm issuer is always required by JWT verification
        }
    }
}

impl Team {
    pub fn validate(&self) -> Result<(), ConfigError> {
        let origin = https(&self.public_origin)?;
        if origin.origin().ascii_serialization() != self.public_origin {
            return Err("public_origin must be a canonical HTTPS origin without a trailing slash");
        }
        match &self.oidc {
            Provider::Google { hosted_domain } => {
                if !hosted_domain.contains('.')
                    || hosted_domain.split('.').any(|part| {
                        part.is_empty()
                            || !part.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
                    })
                {
                    return Err("Google requires an explicit hosted domain");
                }
            }
            Provider::Entra { tenant_id } => {
                if uuid::Uuid::parse_str(tenant_id)
                    .map_or(true, |id| id.is_nil() || id.to_string() != *tenant_id)
                {
                    return Err("Entra requires a canonical tenant UUID");
                }
            }
            Provider::Keycloak { issuer } => {
                let url = https(issuer)?;
                if url.as_str() != issuer
                    || !url
                        .path()
                        .rsplit_once("/realms/")
                        .is_some_and(|(_, r)| !r.is_empty() && !r.contains('/'))
                {
                    return Err("Keycloak requires an exact realm issuer");
                }
            }
        }
        if self.client_id.trim().is_empty()
            || self.clients.is_empty()
            || !(5..=900).contains(&self.access_seconds)
        {
            return Err("invalid OIDC client, registered clients or access lifetime");
        }
        for (id, uri) in &self.clients {
            let url = Url::parse(uri).map_err(|_| "invalid redirect URI")?;
            let loopback = url.scheme() == "http" && url.host_str() == Some("127.0.0.1");
            if id.is_empty()
                || id.len() > 128
                || url.as_str() != uri
                || !url.username().is_empty()
                || url.password().is_some()
                || url.query().is_some()
                || url.fragment().is_some()
                || (!loopback && url.scheme() != "https")
            {
                return Err("register exact HTTPS or IPv4 loopback redirect URIs");
            }
        }
        Ok(())
    }
    pub fn accepts_redirect(&self, id: &str, uri: &str) -> bool {
        let Some(registered) = self.clients.get(id) else {
            return false;
        };
        if registered == uri {
            return true;
        }
        let Ok(mut url) = Url::parse(uri) else {
            return false;
        };
        if url.as_str() != uri
            || url.scheme() != "http"
            || url.host_str() != Some("127.0.0.1")
            || url.port().is_none_or(|p| p == 0)
        {
            return false;
        }
        // A registered loopback URI without a port permits an ephemeral port only.
        url.set_port(None).is_ok() && url.as_str() == registered
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn tenant_and_domain_are_explicit() {
        let google = Provider::Google {
            hosted_domain: "example.org".into(),
        };
        assert!(google.admits(Some("EXAMPLE.ORG"), None));
        assert!(!google.admits(None, None));
        assert!(!google.admits(Some("other.example.org"), None));
        let entra = Provider::Entra {
            tenant_id: "tenant-1".into(),
        };
        assert!(entra.admits(None, Some("tenant-1")));
        assert!(!entra.admits(None, Some("tenant-2")));
        assert!(!entra.admits(None, None));
    }
}
