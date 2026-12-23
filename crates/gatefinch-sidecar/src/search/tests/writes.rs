use super::*;

fn fixture() -> [Tool; 3] {
    let tool = |name: &'static str, aliases: &[&str]| {
        Tool::new(
            name,
            "Check permissions before changing database rows.",
            serde_json::Map::new(),
        )
        .with_meta(serde_json::from_value(json!({"gatefinch/aliases": aliases})).unwrap())
    };
    [
        tool("db.update", &["MySQL update", "数据库修改", "edit row"])
            .with_annotations(ToolAnnotations::new().read_only(false)),
        tool("cache.delete", &["Redis delete", "缓存删除", "删除缓存键"])
            .with_annotations(ToolAnnotations::new().destructive(true)),
        tool("db.history", &["修改", "历史记录"])
            .with_annotations(ToolAnnotations::new().read_only(true)),
    ]
}

fn search(args: Value) -> Value {
    serde_json::from_value::<Lookup>(args)
        .unwrap()
        .render(&fixture())
        .structured_content
        .unwrap()
}

#[test]
fn reject_fragments_and_qualified_write_phrases() {
    for request in [
        json!({"resource":"缓存", "action":"不要删除缓存键"}),
        json!({"resource":"数据库", "action":"查看数据库修改记录"}),
        json!({"resource":"MySQL", "action":"date"}),
        json!({"action":"upda"}),
        json!({"query":"db changing"}),
        json!({"query":"cache deleted"}),
        json!({"query":"permissions"}),
        json!({"query":"db.update history"}),
        json!({"query":"unrelated update"}),
    ] {
        let result = search(request.clone());
        assert!(!result.to_string().contains("may_write"), "{request}");
    }
}

#[test]
fn write_discovery_keeps_explicit_names_aliases_and_browsing() {
    for (expected, args) in [
        ("db.update", json!({"resource":"MySQL", "action":"UPDATE"})),
        ("db.update", json!({"resource":"数据库", "action":"修改"})),
        ("db.update", json!({"query":"db update"})),
        ("db.update", json!({"query":"db.update"})),
        ("db.update", json!({"query":"edit row"})),
        ("cache.delete", json!({"resource":"缓存", "action":"删除"})),
        ("cache.delete", json!({"query":"缓存 删除缓存键"})),
        ("cache.delete", json!({"query":"Redis delete"})),
        ("cache.delete", json!({"source":"cache", "action":"delete"})),
    ] {
        let reply = search(args.clone());
        assert_eq!(reply["matches"][0]["name"], expected, "{args}");
        assert_eq!(reply["matches"][0]["may_write"], true);
    }
    assert_eq!(search(json!({"source":"cache"}))["total"], 1);
    assert_eq!(search(json!({"name":"db.update"}))["may_write"], true);
    assert_eq!(
        search(json!({"source":"cache","name":"db.update"}))["total"],
        0
    );
}

#[test]
fn weak_read_matches_survive_a_filtered_write_in_either_lookup() {
    let result = search(json!({"queries":[
        {"resource":"db","action":"查看修改历史"},
        {"resource":"cache","action":"delete"}
    ]}));
    assert_eq!(result["results"][0]["total"], 1);
    assert_eq!(result["results"][0]["matches"][0]["name"], "db.history");
    assert_eq!(result["results"][1]["matches"][0]["may_write"], true);
}
