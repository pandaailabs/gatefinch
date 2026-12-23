use crate::{
    connection::{Connection, Response, failure},
    team::Team,
};
use std::{ffi::OsString, path::PathBuf};

#[derive(Clone, Copy, Eq, PartialEq)]
pub enum Login {
    Interactive,
    Directory,
    Restore,
}

pub enum Profile {
    Demo(PathBuf),
    Team(Team),
}
impl Profile {
    pub fn parse(args: &[OsString]) -> Result<Self, &'static str> {
        let usage = "usage: gatefinch-sidecar --demo DIRECTORY | --gateway https://HOST/mcp [--ca-file PATH] [--profile NAME | --session-only]";
        match args {
            [flag, path] if flag == "--demo" => Ok(Self::Demo(path.into())),
            [flag, endpoint, rest @ ..] if flag == "--gateway" => {
                let mut iter = rest.iter();
                let mut memory = false;
                let mut ca = None;
                let mut label = None;
                while let Some(arg) = iter.next() {
                    if arg == "--session-only" && !memory {
                        memory = true;
                    } else if arg == "--profile" && label.is_none() {
                        label = Some(iter.next().and_then(|s| s.to_str()).ok_or(usage)?);
                    } else if arg == "--ca-file" && ca.is_none() {
                        ca = Some(PathBuf::from(iter.next().ok_or(usage)?));
                    } else {
                        return Err(usage);
                    }
                }
                Team::new(
                    endpoint.to_str().ok_or(usage)?,
                    ca.as_deref(),
                    memory,
                    label,
                )
                .map(Self::Team)
            }
            _ => Err(usage),
        }
    }
    pub async fn login(&self, intent: Login) -> Result<Connection, Response> {
        match self {
            Self::Demo(dir) if intent != Login::Restore => {
                Connection::demo(dir, intent == Login::Interactive).await
            }
            Self::Demo(_) => Err(failure("login_required", "open_login", false)),
            Self::Team(team) => {
                let auth = team
                    .start(intent == Login::Interactive)
                    .await
                    .map_err(|e| e.response())?;
                Connection::team(auth).await
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn profiles_are_named_only_for_persistent_team_logins() {
        let valid = |rest: &[&str]| {
            let args = ["--gateway", "https://example.org/mcp"]
                .into_iter()
                .chain(rest.iter().copied())
                .map(OsString::from)
                .collect::<Vec<_>>();
            Profile::parse(&args).is_ok()
        };
        assert!(valid(&["--profile", "editor_2-A"]));
        for bad in [
            "",
            "a/b",
            "../outside",
            "user@example.test",
            &"x".repeat(65),
        ] {
            assert!(!valid(&["--profile", bad]));
        }
        assert!(!valid(&["--profile", "one", "--session-only"]));
        assert!(!valid(&["--profile", "a", "--profile", "b"]));
        assert!(!valid(&["--profile"]));
    }

    #[test]
    fn reject_mixed_mode_and_noncanonical_origins() {
        for origin in [
            "http://localhost/mcp",
            "https://user@example.org/mcp",
            "https://example.org/mcp?x",
            "https://example.org/other",
            "https://example.org/mcp#",
        ] {
            assert!(Profile::parse(&["--gateway".into(), origin.into()]).is_err());
        }
        assert!(
            Profile::parse(&["--demo".into(), "demo".into(), "--session-only".into()]).is_err()
        );
        assert!(
            Profile::parse(&[
                "--gateway".into(),
                "https://example.org/mcp".into(),
                "--session-only".into()
            ])
            .is_ok()
        );
    }
}
