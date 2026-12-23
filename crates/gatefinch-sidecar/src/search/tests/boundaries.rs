use super::*;

fn tool(name: &'static str, description: &'static str, aliases: &[&str]) -> Tool {
    Tool::new(name, description, serde_json::Map::new())
        .with_meta(serde_json::from_value(json!({"gatefinch/aliases":aliases})).unwrap())
}

fn lookup(tools: &[Tool], args: Value) -> Value {
    serde_json::from_value::<Lookup>(args)
        .unwrap()
        .render(tools)
        .structured_content
        .unwrap()
}

#[test]
fn abbreviation_in_record_prefix_is_not_a_source_name() {
    let tools = [
        tool(
            "incidents.status",
            "Read incidents status. 事故状态",
            &["运行状态"],
        ),
        tool(
            "builds.status",
            "Read builds status. 构建状态",
            &["运行状态"],
        ),
    ];
    assert_eq!(lookup(&tools, json!({"resource":"CI"}))["total"], 0);
    for keyword in ["CI-1832 状态", "status"] {
        let result = lookup(&tools, json!({"resource":"CI","query": keyword}));
        assert_eq!(result["partial"], true);
        assert_eq!(result["total"], 2);
        assert!(result["hint"].is_string());
        assert!(!result.to_string().contains("CI-1832"));
    }
    let selected = lookup(&tools, json!({"resource":"构建","query":"CI-1832 状态"}));
    assert_eq!(selected["total"], 1);
    assert_eq!(selected["matches"][0]["name"], "builds.status");
}

#[test]
fn short_terms_need_boundaries_in_names_phrases_descriptions_and_aliases() {
    for (text, term) in [
        ("incidents", "ci"),
        ("pci.status", "ci.status"),
        ("cache target", "get"),
        ("pci status", "ci status"),
        ("list apis", "list api"),
        ("budget", "ge"),
        ("updated", "up"),
        ("ip6", "ip"),
        ("v12", "v1"),
        ("query logs", "log"),
    ] {
        assert!(!terms::literal(text, term), "{text} / {term}");
    }
    let unrelated = tool("pci.status", "Read PCI status", &["PCI status"]);
    assert!(rank(&unrelated, "ci status") < COMPLETE);
    assert!(rank(&unrelated, "ci.status") < COMPLETE);
    for query in ["ci", "pc"] {
        assert_eq!(rank(&unrelated, query), 0);
    }
    assert_eq!(
        resolve(&["devices.target"], json!({"query":"get"}))["total"],
        0
    );
}

#[test]
fn separators_mixed_scripts_aliases_and_plurals_still_work() {
    for (text, term) in [
        ("pci/ci 检测", "ci"),
        ("构建ci状态", "ci"),
        ("get_by_id", "id"),
        ("read pci status, then ci status", "ci status"),
        ("services.cluster-info", "clust"),
        ("api-v1", "v1"),
        ("查询日志", "日志"),
    ] {
        assert!(terms::literal(text, term), "{text} / {term}");
    }
    assert_eq!(
        resolve(&["jobs.get"], json!({"resource":"job","action":"get"}))["total"],
        1
    );
    let tools = [
        tool("incidents.status", "Read incidents status", &[]),
        tool("builds.status", "构建状态", &["CI status", "CI 状态"]),
        tool("builds.cancel", "Cancel CI", &["CI cancel"])
            .with_annotations(ToolAnnotations::new().destructive(true)),
    ];
    let results = lookup(
        &tools,
        json!({"queries":[
            {"resource":"CI","action":"status"},
            {"query":"CI 状态","source":"incidents"}
        ]}),
    );
    assert_eq!(results["results"][0]["total"], 1);
    assert_eq!(results["results"][0]["matches"][0]["name"], "builds.status");
    assert_eq!(results["results"][1]["total"], 0);
    assert_eq!(lookup(&tools, json!({"query":"ci"}))["total"], 1);
    assert_eq!(
        lookup(&tools, json!({"query":"ci cancel"}))["matches"][0]["may_write"],
        true
    );
}
