use super::*;
use rmcp::model::ToolAnnotations;
fn resolve(names: &[&'static str], args: Value) -> Value {
    let tools = names
        .iter()
        .map(|name| Tool::new(*name, "read", serde_json::Map::new()))
        .collect::<Vec<_>>();
    serde_json::from_value::<Search>(args)
        .unwrap()
        .render(&tools)
        .structured_content
        .unwrap()
}

#[test]
fn partial_matches_warn_without_offering_declared_writes() {
    let tools = [
        Tool::new("store.fetch", "Fetch", serde_json::Map::new())
            .with_annotations(ToolAnnotations::new().read_only(true)),
        Tool::new("store.erase", "Erase", serde_json::Map::new())
            .with_annotations(ToolAnnotations::new().destructive(true)),
        Tool::new("store.edit", "Edit", serde_json::Map::new())
            .with_annotations(ToolAnnotations::new().read_only(false)),
        Tool::new("store.check", "Check", serde_json::Map::new()),
    ];
    let run = |args| {
        serde_json::from_value::<Search>(args)
            .unwrap()
            .render(&tools)
            .structured_content
            .unwrap()
    };
    let weak = run(json!({"resource":"store","action":"expunge"}));
    assert_eq!(weak["total"], 2);
    assert_eq!(weak["partial"], true);
    assert!(weak["hint"].is_string());
    assert_eq!(weak["matches"][0]["name"], "store.check");
    assert_eq!(weak["matches"][1]["name"], "store.fetch");
    assert!(!weak.to_string().contains("expunge"));
    assert_eq!(run(json!({"query":"unknown erase"}))["total"], 0);
    assert_eq!(run(json!({}))["total"], 4);
    for action in ["edit", "erase"] {
        let name = format!("store.{action}");
        let exact = run(json!({"resource":"store","action":action}));
        assert_eq!(exact["total"], 1);
        assert_eq!(exact["matches"][0]["may_write"], true);
        assert!(exact.get("partial").is_none());
        assert_eq!(run(json!({"name":name}))["may_write"], true);
        let hidden = run(json!({"source":"unrelated","name":name}));
        assert_eq!(hidden["total"], 0);
        assert!(!hidden.to_string().contains("may_write"));
    }
}

#[test]
fn paired_results_do_not_share_partial_warnings() {
    let tools = ["store.fetch", "store.edit"].map(|name| {
        Tool::new(name, "Tool", serde_json::Map::new())
            .with_annotations(ToolAnnotations::new().read_only(name == "store.fetch"))
    });
    let request: Lookup = serde_json::from_value(json!({
        "queries":[{"query":"store unknown"}, {"query":"store edit"}]
    }))
    .unwrap();
    let output = request.render(&tools).structured_content.unwrap();
    assert_eq!(output["results"][0]["partial"], true);
    assert_eq!(output["results"][0]["total"], 1);
    assert!(output["results"][1].get("partial").is_none());
    assert_eq!(output["results"][1]["matches"][0]["may_write"], true);
}

#[test]
fn search_only_discloses_bounded_declared_field_names() {
    let schema = |fields: Value| {
        let input = json!({
            "properties": {
                "key":{"type":"string","default":"private-marker"},
                "range":{"type":"string","examples":["private-marker"]},
                "line\nbreak":{}, ("a".repeat(49)):{}
            },
            "required":fields
        });
        Tool::new("ledger.get", "read", input.as_object().unwrap().clone())
    };
    let valid = schema(json!(["key", "range"]));
    assert_eq!(
        summary(&valid),
        json!({"name":"ledger.get","description":"read","required":["key","range"]})
    );
    for fields in [
        json!(null),
        json!([]),
        json!(["key", false]),
        json!(["undeclared"]),
        json!(["key", "line\nbreak"]),
        json!(["a".repeat(49)]),
        json!(vec!["key"; 7]),
    ] {
        assert_eq!(
            summary(&schema(fields)),
            json!({"name":"ledger.get","description":"read"})
        );
    }
}

#[test]
fn resource_and_action_support_joint_and_free_text_search() {
    let tools = ["ledger.notes", "ledger.owner", "orders.owner"];
    let expected = resolve(&tools, json!({"query":"ledger owner"}));
    assert_eq!(expected["total"], 1);
    for args in [
        json!({"resource":"ledger","action":"owner"}),
        json!({"resource":"ledger","query":"owner"}),
        json!({"query":"ledger","action":"owner"}),
    ] {
        assert_eq!(resolve(&tools, args), expected);
    }
    let filtered = resolve(
        &tools,
        json!({"resource":"ledger","action":"owner","source":"private","name":"ledger.owner"}),
    );
    assert_eq!(filtered["total"], 0);
    assert!(!filtered.to_string().contains("ledger.owner"));
}

#[test]
fn structured_terms_are_bounded() {
    for bad in [
        json!({"resource":"  "}),
        json!({"action":"汉".repeat(129)}),
        json!({"query":"a".repeat(511),"resource":"extra"}),
    ] {
        let search: Search = serde_json::from_value(bad).unwrap();
        let result = search.render(&[]);
        assert_eq!(result.is_error, Some(true));
        assert_eq!(
            result.structured_content.unwrap()["error_type"],
            "invalid_arguments"
        );
    }
}

#[test]
fn full_matches_exclude_action_only_noise() {
    let names = ["accounts.get", "invoices.get", "accounts.notes"];
    let result = resolve(&names, json!({"query":"invoice ACC-4 details"}));
    assert_eq!(result["total"], 1);
    assert_eq!(result["matches"][0]["name"], "invoices.get");
    assert_eq!(
        resolve(
            &names,
            json!({"source":"accounts","query":"INV-38 details"})
        )["matches"][0]["name"],
        "accounts.get"
    );
}

#[test]
fn prefix_only_breaks_unambiguous_ties() {
    let names = [
        "accounts.get",
        "invoices.get",
        "invoices.notes",
        "inventory.get",
    ];
    let result = resolve(&names[..3], json!({"query":"INV-3FA92 details","limit":1}));
    assert_eq!(result["matches"][0]["name"], "invoices.get");
    assert_eq!(result["total"], 2);
    assert_eq!(resolve(&names, json!({"query":"INV-3FA92"}))["total"], 0);
    for q in ["INV-4 details", "AC-53 details", "INV-3 ACC-4 details"] {
        let r = resolve(&names, json!({"query":q,"limit":1}));
        assert_eq!(r["matches"][0]["name"], "accounts.get");
        assert!(r["hint"].is_string());
        assert!(!r.to_string().contains(q));
    }
}

#[test]
fn chinese_alias_qualifies_an_existing_match_only() {
    let tool = Tool::new("invoices.events", "发票事件", serde_json::Map::new()).with_meta(
        serde_json::from_value(json!({"gatefinch/aliases":["活动", "明细表", "单"]})).unwrap(),
    );
    assert!(rank(&tool, "发票 活动记录") > 0);
    assert!(rank(&tool, "发票 最近活动") > 0);
    assert!(rank(&tool, "发票 月度明细表") > 0);
    for query in [
        "活动记录",
        "客户 活动记录",
        "发票 单位名称",
        "发票 活动记录 月度明细表",
    ] {
        assert_eq!(rank(&tool, query), 0);
    }
    let exact = Tool::new("invoices.log", "发票活动记录", serde_json::Map::new());
    assert!(rank(&exact, "发票 活动记录") > rank(&tool, "发票 活动记录"));
}

#[test]
fn chinese_qualifiers_require_a_matching_term() {
    let tool = Tool::new("invoices.notes", "发票备注", serde_json::Map::new());
    assert!(rank(&tool, "发票 INV-130 备注信息") > 0);
    assert!(rank(&tool, "发票备注 REF-39BAC") > 0);
    assert_eq!(rank(&tool, "备注信息"), 0);
    assert_eq!(rank(&tool, "客户 备注信息"), 0);
}

#[test]
fn combined_input_resolves_only_visible_names() {
    let t = Tool::new("billing.lookup", "Read invoices", serde_json::Map::new());
    for name in ["billing.lookup", "billing", "secret.lookup"] {
        let search: Search =
            serde_json::from_value(json!({"query":"billing","name":name})).unwrap();
        let data = search
            .render(std::slice::from_ref(&t))
            .structured_content
            .unwrap();
        if name == "billing.lookup" {
            assert_eq!(data["name"], name);
        } else {
            assert_eq!(data["matches"][0]["name"], "billing.lookup");
        }
    }
}
#[test]
fn mixed_record_keys_do_not_hide_actions() {
    let get = Tool::new("items.get", "Read item", serde_json::Map::new());
    let other = Tool::new("items.count", "Count items", serde_json::Map::new());
    assert!(rank(&get, "item TXT-42 details") > rank(&other, "item TXT-42 details"));
    assert_eq!(rank(&get, "TXT-42"), 0);
}

#[test]
fn matches_resource_inflections_and_separators() {
    let t = Tool::new(
        "repositories.owner",
        "Who maintains it?",
        serde_json::Map::new(),
    );
    assert!(rank(&t, "repository owner") > 0);
    assert!(rank(&t, "repository/owner") > 0);
    assert!(rank(&t, "unrelated owner") < rank(&t, "repository owner"));
    assert_eq!(rank(&t, "unrelated words only"), 0);
    assert_eq!(rank(&t, "..."), 0);
}

#[test]
fn long_han_qualifiers_use_configured_aliases_with_a_second_term() {
    let bill = Tool::new("billing.refund", "账单", serde_json::Map::new())
        .with_meta(serde_json::from_value(json!({"gatefinch/aliases":["退款","费"]})).unwrap());
    assert!(rank(&bill, "账单 最近的退款进度") > 0);
    for miss in ["最近的退款进度", "会员 最近的退款进度", "账单 本月费用变化"]
    {
        assert_eq!(rank(&bill, miss), 0);
    }
}

#[test]
fn paired_lookups_keep_filters_order_and_summary_limits() {
    let tools =
        ["billing.get", "users.get"].map(|name| Tool::new(name, "read", serde_json::Map::new()));
    let lookup: Lookup = serde_json::from_value(json!({
        "queries":[{"query":"get","source":"users"},{"resource":"billing","action":"get"}]
    }))
    .unwrap();
    let result = lookup.render(&tools).structured_content.unwrap();
    assert_eq!(result["results"][0]["matches"][0]["name"], "users.get");
    assert_eq!(result["results"][0]["total"], 1);
    assert_eq!(result["results"][1]["matches"][0]["name"], "billing.get");
    assert!(!result.to_string().contains("inputSchema"));
    for bad in [
        json!({"query":"read","queries":[{"query":"get"},{"query":"get"}]}),
        json!({"source":"users","queries":[{"query":"get"},{"query":"get"}]}),
        json!({"queries":[]}),
        json!({"queries":[{"query":"get"}]}),
        json!({"queries":[{"query":"get"},{"query":"get"},{"query":"get"}]}),
        json!({"queries":[{"query":"get"},{"query":"get","limit":6}]}),
        json!({"queries":[{"query":"get"},{"query":"get","name":"users.get"}]}),
        json!({"queries":[{"query":"get"},{"query":" " }]}),
        json!({"queries":[{"query":"get"},{"query":"get","arguments":{}}]}),
        json!({"queries":[{"query":"get"},{"action":"a".repeat(129)}]}),
    ] {
        if let Ok(q) = serde_json::from_value::<Lookup>(bad) {
            let output = q.render(&tools);
            assert_eq!(output.is_error, Some(true));
            assert!(
                !output
                    .structured_content
                    .unwrap()
                    .to_string()
                    .contains("billing.get")
            );
        }
    }
}

#[test]
fn participles_require_an_independent_resource_match() {
    let tools = [
        "accounts.exports",
        "accounts.notes",
        "shipments.exports",
        "archive.exported",
    ];
    for term in ["exported", "exporting"] {
        let query = format!("customer account {term} files");
        let result = resolve(&tools[..3], json!({"query":query}));
        assert_eq!(result["total"], 1);
        assert_eq!(result["matches"][0]["name"], "accounts.exports");
    }
    assert_eq!(
        resolve(&tools[..3], json!({"query":"exporting"}))["total"],
        0
    );
    assert_eq!(
        resolve(&tools, json!({"query":"archive exported"}))["matches"][0]["name"],
        "archive.exported"
    );
    assert_eq!(
        resolve(
            &["records.credited"],
            json!({"query":"incoming record edited items"})
        )["total"],
        0
    );
    assert_eq!(
        resolve(
            &["records.red"],
            json!({"query":"record unrelated collected files"})
        )["total"],
        0
    );
    assert_eq!(
        resolve(
            &["records.links"],
            json!({"query":"accounting record linked objects"})
        )["total"],
        1
    );
}

#[test]
fn role_suffix_only_matches_explicit_alias_with_an_anchor() {
    let alias = |value: &str| {
        Tool::new("accounts.owner", "账户负责人", serde_json::Map::new())
            .with_meta(serde_json::from_value(json!({"gatefinch/aliases":[value]})).unwrap())
    };
    let role = alias("管理者");
    assert!(rank(&role, "账户 管理人") > 0);
    assert!(rank(&alias("管理人"), "账户 管理者") > 0);
    let exact = alias("管理人");
    assert!(rank(&exact, "账户 管理人") > rank(&role, "账户 管理人"));
    for miss in [
        "管理人",
        "仓单 管理人",
        "账户 管理费",
        "账户 管理所",
        "账户 理人",
    ] {
        assert_eq!(rank(&role, miss), 0);
    }
    assert_eq!(rank(&alias("理者"), "账户 理人"), 0);
    assert_eq!(rank(&alias("财务管理者"), "账户 管理人"), 0);
}

#[test]
fn verb_fallback_preserves_exact_actions_and_source_filter() {
    let names = [
        "reports.archive",
        "users.archived",
        "reports.archived",
        "users.archive",
    ];
    let result = resolve(&names, json!({"query":"reports archived"}));
    assert_eq!(result["matches"][0]["name"], "reports.archived");
    let result = resolve(
        &names,
        json!({"query":"report archiving", "source":"reports"}),
    );
    assert_eq!(result["matches"][0]["name"], "reports.archive");
    assert!(!result.to_string().contains("users."));
    assert_eq!(
        resolve(&["orders.credited"], json!({"query":"edited"}))["total"],
        0
    );
}

mod boundaries;
mod writes;
