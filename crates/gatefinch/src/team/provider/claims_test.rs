//! Exercise the real signed-token path with a loopback-only fixture.
//! No test URLs or environment overrides are compiled into the server.
use super::*;
use gatefinch::identity::Provider;

#[tokio::test]
#[ignore = "tests/cloud_claims.py supplies one-use codes and a temporary TLS root"]
async fn signed_organization_claims() {
    let port: u16 = std::env::var("GF_FIXTURE_PORT").unwrap().parse().unwrap();
    let host = format!("https://localhost:{port}/realms/demo");
    let root = std::env::var("GF_FIXTURE_CA").unwrap();
    let ca = reqwest::Certificate::from_pem(&std::fs::read(root).unwrap()).unwrap();
    let http = Client::builder()
        .no_proxy()
        .https_only(true)
        .redirect(reqwest::redirect::Policy::none())
        .add_root_certificate(ca)
        .timeout(Duration::from_secs(5))
        .build()
        .unwrap();
    let config: Team = serde_json::from_str(&std::env::var("GF_FIXTURE_TEAM").unwrap()).unwrap();
    config.validate().unwrap();
    assert!(matches!(
        config.oidc,
        Provider::Google { .. } | Provider::Entra { .. }
    ));
    let provider = IdentityProvider {
        token_client: http.clone(),
        keys_client: http,
        endpoints: Discovery {
            issuer: config.oidc.issuer(),
            authorization_endpoint: format!("{host}/authorize"),
            token_endpoint: format!("{host}/token"),
            jwks_uri: format!("{host}/keys"),
        },
        secret: std::env::var("GF_FIXTURE_SECRET").unwrap(),
        callback: format!("{}/oidc/callback", config.public_origin),
        authorization: Url::parse(&format!("{host}/authorize")).unwrap(),
    };
    let cases: Vec<(String, bool)> =
        serde_json::from_str(&std::env::var("GF_FIXTURE_CASES").unwrap()).unwrap();
    assert!(cases.len() >= 5 && cases.iter().any(|(_, ok)| *ok));
    for (index, (code, accepted)) in cases.into_iter().enumerate() {
        let tx = Transaction {
            state: random(),
            nonce: std::env::var("GF_FIXTURE_NONCE").unwrap(),
            verifier: std::env::var("GF_FIXTURE_VERIFIER").unwrap(),
        };
        match provider.finish(&config, tx, &code).await {
            Ok(identity) if accepted => {
                assert_eq!(identity.issuer, config.oidc.issuer());
                assert!(identity.subject == "member");
            }
            Err(LoginError::Denied) if !accepted => (),
            _ => panic!("unexpected signed-claim result in case {index}"),
        }
    }
}
