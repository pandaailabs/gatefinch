use gatefinch::config::Loader;
use tokio::sync::watch;
const SAMPLE: &str = include_str!("../../../examples/remote.yaml");

#[test]
fn strict_validation_blocks_partial_or_ambiguous_plans() {
    for bad in [
        SAMPLE.replace("version: 1", "version: 2"),
        SAMPLE.replace("issues.get", "issues.missing"),
        SAMPLE.replace("concurrency: 8", "concurrency: 0"),
        SAMPLE.replace("timeout_ms", "timeut_ms"),
        SAMPLE.replace("127.0.0.1", "example.org"),
        SAMPLE.replace("[get]", "[get, get]"),
        SAMPLE.replace("issues:", "issues.invalid:"),
        SAMPLE.replace("kind: mcp", "kind: mcp\n      extra: true"),
        SAMPLE.replace("issues.get", "issues.*"),
    ] {
        assert!(Loader::default().check(&bad).is_err());
    }
}

#[test]
fn production_and_implicit_environment_reject_write_before_connecting() {
    for env in ["", "environment: production, "] {
        let yaml = format!(
            "version: 1\nsources:\n  one:\n    backend: {{kind: redis, {env}write: true, url_env: MISSING, prefix: demo}}\nroles: {{}}"
        );
        assert_eq!(
            Loader::default().check(&yaml),
            Err("production data sources are read-only")
        );
    }
}

#[tokio::test]
async fn invalid_plan_never_changes_revision_or_notifies() {
    let (tx, rx) = watch::channel(0);
    let mut loader = Loader::default();
    let runtime = loader
        .start(false, "version: 1\nsources: {}\nroles: {}", &tx)
        .unwrap();
    assert!(
        loader
            .reload(&SAMPLE.replace("issues.get", "bogus"), &runtime, &tx)
            .is_err()
    );
    assert_eq!(runtime.revision(), 1);
    assert!(!rx.has_changed().unwrap());
    loader.reload(SAMPLE, &runtime, &tx).unwrap();
    assert_eq!(runtime.revision(), 2);
    assert!(rx.has_changed().unwrap());
}

#[tokio::test]
async fn local_config_must_not_start_a_team_listener() {
    let (tx, _) = watch::channel(0);
    assert!(Loader::default().start(true, SAMPLE, &tx).is_err());
}
