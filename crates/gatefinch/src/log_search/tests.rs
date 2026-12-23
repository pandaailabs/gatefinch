use super::*;

fn options(provider: &str) -> Options {
    let mut o: Options = serde_json::from_value(json!({
        "provider":provider,"url":"http://127.0.0.1:4321/prefix","services":["billing"]
    }))
    .unwrap();
    if !o.loki() {
        o.index = Some("app-*".into())
    }
    o
}

fn query(o: &Options) -> Query {
    Query::new(
        json!({"service":"billing","end_ms":1700000000000u64,"limit":50})
            .as_object()
            .unwrap()
            .clone(),
        o,
    )
    .unwrap()
}

#[test]
fn checks_provider_fields_and_origin_before_activation() {
    let mut o = options("loki");
    assert_eq!(
        o.connect().unwrap().url.path(),
        "/prefix/loki/api/v1/query_range"
    );
    for url in [
        "http://untrusted.example",
        "https://example.org/?a=b",
        "https://user@example.org",
        "file:///tmp/a",
    ] {
        o.url = url.into();
        assert!(o.connect().is_err());
    }
    for label in ["a.b", "1label", "job=~", ".", ""] {
        let mut o = options("loki");
        o.service_field = Some(label.into());
        assert!(o.connect().is_err());
    }
    let mut o = options("opensearch");
    assert_eq!(o.connect().unwrap().url.path(), "/prefix/app-*/_search");
    for index in ["*", "../x", "a,b", "foo*/_doc", "_all", ".private*", "foo?"] {
        o.index = Some(index.into());
        assert!(o.connect().is_err());
    }
    let mut o = options("elasticsearch");
    o.services.push("billing".into());
    assert!(o.connect().is_err());
}

#[test]
fn only_projection_is_returned_and_partial_results_fail_closed() {
    let mut o = options("elasticsearch");
    o.service_field = Some("service.name.keyword".into());
    let q = query(&o);
    let mut data = json!({"_shards":{"failed":0},"timed_out":false,"hits":{"hits":[{"_source":{
        "service":{"name":"billing"},"log.level":"ERROR","trace.id":"event1",
        "@timestamp":"2023-11-14T22:13:20.000Z","message":"failure","other":"private"
    }}]}});
    let result = result::normalize(&o, &q, &data)
        .unwrap()
        .structured_content
        .unwrap();
    assert_eq!(result["events"][0]["timestamp_ms"], q.end);
    assert_eq!(result["sample_levels"]["ERROR"], 1);
    assert!(!result.to_string().contains("private"));
    data["hits"]["hits"][0]["_source"]["service"]["name"] = json!("outside");
    assert_eq!(
        result::normalize(&o, &q, &data).unwrap_err(),
        "schema_mismatch"
    );
    data["_shards"]["failed"] = json!(1);
    assert_eq!(result::normalize(&o, &q, &data).unwrap_err(), "unavailable");
    data["timed_out"] = json!(true);
    assert_eq!(result::normalize(&o, &q, &data).unwrap_err(), "timeout");
}

#[test]
fn loki_merges_streams_sanitizes_and_budgets_the_wire_payload() {
    let o = options("loki");
    let q = query(&o);
    let mut data = json!({"status":"success","data":{"resultType":"streams","result":[
        {"stream":{"service_name":"billing"},"values":[["1699999999999000000","payment delayed"]]},
        {"stream":{"service_name":"billing"},"values":[["1700000000000000000","Authorization: synthetic"]]}
    ]}});
    let v = result::normalize(&o, &q, &data)
        .unwrap()
        .structured_content
        .unwrap();
    assert_eq!(v["events"][0]["message"], "[redacted]");
    assert_eq!(v["events"][1]["message"], "payment delayed");
    for marker in [
        "cookie", "PASSWORD", "api-key", "Bearer ", "Token", "secret",
    ] {
        data["data"]["result"][1]["values"][0][1] =
            json!(format!("{}{}=sensitive", "x".repeat(500), marker));
        assert!(
            !result::normalize(&o, &q, &data)
                .unwrap()
                .structured_content
                .unwrap()
                .to_string()
                .contains("sensitive")
        );
    }
    for long in ["界", "\\", "\""] {
        data["data"]["result"][0]["values"] =
            json!(vec![json!(["1699999999999000000", long.repeat(800)]); 49]);
        let result = result::normalize(&o, &q, &data).unwrap();
        assert!(serde_json::to_vec(&result).unwrap().len() <= 16384);
        let v = result.structured_content.unwrap();
        assert_eq!(v["truncated"], true);
        assert!(v["count"].as_u64().unwrap() > 0);
    }
}
