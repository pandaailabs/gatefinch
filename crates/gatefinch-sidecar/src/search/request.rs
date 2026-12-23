//! Paired lookups share a single authorized snapshot. Business execution is separate.
use super::Search;
use crate::connection::{Response, invalid};
use rmcp::model::Tool;
use serde::Deserialize;
use serde_json::json;

#[derive(Deserialize)]
#[serde(untagged, deny_unknown_fields)]
enum Request {
    One(Search),
    Pair { queries: [Search; 2] },
}

#[derive(Deserialize)]
#[serde(transparent)]
pub struct Lookup(Request);

impl Lookup {
    pub fn render(self, tools: &[Tool]) -> Response {
        let queries = match self.0 {
            Request::One(one) => return one.render(tools),
            Request::Pair { queries } => queries,
        };
        let mut results = vec![];
        for search in queries {
            if search.name.is_some()
                || search.limit.is_some_and(|n| n > 5)
                || [&search.query, &search.resource, &search.action]
                    .into_iter()
                    .all(|v| v.as_deref().is_none_or(|s| s.trim().is_empty()))
            {
                return invalid();
            }
            let result = search.render(tools);
            if result.is_error == Some(true) {
                return result;
            }
            let Some(value) = result.structured_content else {
                return invalid();
            };
            results.push(value);
        }
        Response::structured(json!({"results": results}))
    }
}
