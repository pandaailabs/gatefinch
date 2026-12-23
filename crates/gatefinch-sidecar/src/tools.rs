use rmcp::model::Tool;
use serde_json::{Value, json};
fn definition(
    name: &'static str,
    description: &'static str,
    params: Value,
    required: &[&str],
) -> Tool {
    let schema = json!({"type":"object","properties":params,"additionalProperties":false,"required":required});
    Tool::new(name, description, schema.as_object().unwrap().clone())
}

pub fn tools() -> Vec<Tool> {
    vec![
        definition(
            "status",
            "Show local login and directory status. No network.",
            json!({}),
            &[],
        ),
        definition(
            "doctor",
            "Check the active Gateway session and refresh its authorized directory.",
            json!({}),
            &[],
        ),
        definition(
            "open_login",
            "Sign in or switch accounts using the system browser or configured demo profile.",
            json!({}),
            &[],
        ),
        definition(
            "search_capabilities",
            "Find authorized tools. For one action, combine resource and action in one search. Only for two distinct steps, use queries in step order. Each returns up to five summaries. Use name alone to inspect one exact schema. Never invokes a business tool.",
            discovery_schema(),
            &[],
        ),
        // Some clients add empty properties to objects. Keep business fields explicit
        // so schema-constrained model backends can still generate the selected input.
        definition(
            "run",
            "Invoke the selected tool once with its input schema. Report the answer immediately after the final successful step. Never use the answer as a new ID. Never replay uncertain writes.",
            json!({"name":{"type":"string","description":"Full source.tool returned by search_capabilities."},"arguments":{"type":"object","additionalProperties":true,"description":"Input object according to the tool schema, e.g. {\"id\":\"A-1\"}. Copy the requested record ID exactly. Never use the tool name or the answer as an ID."}}),
            &["name", "arguments"],
        ),
    ]
}

fn discovery_schema() -> Value {
    let mut fields = json!({
        "resource":{"type":"string","maxLength":128,"description":"Object type, e.g. invoice or 发票. Exclude IDs."},
        "action":{"type":"string","maxLength":128,"description":"Action, e.g. owner, details, 状态."},
        "query":{"type":"string","maxLength":512,"description":"Free-text resource and action keywords."},
        "source":{"type":"string","description":"Exact source filter."},
        "limit":{"type":"integer","minimum":1,"maximum":5,"default":5}
    });
    let pair = json!({
        "type":"array","minItems":2,"maxItems":2,
        "description":"Two independent lookups. Use alone. Each requires query, resource or action. Returns results in input order.",
        "items":{"type":"object","additionalProperties":false,"properties":fields,
            "anyOf":[{"required":["query"]},{"required":["resource"]},{"required":["action"]}]}
    });
    fields["limit"]["maximum"] = json!(10);
    fields["name"] =
        json!({"type":"string","maxLength":128,"description":"Exact source.tool to inspect."});
    fields["queries"] = pair;
    fields
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn run_keeps_dynamic_tool_inputs_open_and_the_envelope_closed() {
        let run = tools().into_iter().find(|t| t.name == "run").unwrap();
        let schema = run.input_schema.as_ref();
        assert_eq!(schema["additionalProperties"], false);
        assert_eq!(schema["required"], json!(["name", "arguments"]));
        let arguments = &schema["properties"]["arguments"];
        assert_eq!(arguments["type"], "object");
        // Clients may insert empty properties. The chosen tool defines the fields.
        assert_eq!(arguments["additionalProperties"], true);
        assert!(arguments.get("properties").is_none());
    }
}
