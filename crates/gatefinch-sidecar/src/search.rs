mod request;
mod terms;
use crate::connection::{Response, invalid};
pub use request::Lookup;
use rmcp::model::Tool;
use serde::Deserialize;
use serde_json::{Value, json};

const COMPLETE: u32 = 25;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Search {
    query: Option<String>,
    resource: Option<String>,
    action: Option<String>,
    name: Option<String>,
    source: Option<String>,
    limit: Option<usize>,
}

fn record_prefix(word: &str) -> Option<&str> {
    let (prefix, suffix) = word
        .trim_matches(|c: char| !c.is_alphanumeric())
        .split_once('-')?;
    (!prefix.is_empty()
        && prefix.bytes().all(|b| b.is_ascii_alphabetic())
        && suffix.bytes().any(|b| b.is_ascii_digit())
        && suffix.bytes().all(|b| b.is_ascii_hexdigit()))
    .then_some(prefix)
}

// A record key can break a tie among already matching actions. It cannot
// make a tool eligible or override a resource named in the query.
fn source_hint<'a>(query: &'a str, tools: impl Iterator<Item = &'a Tool>) -> Option<&'a str> {
    let mut keys = query.split_whitespace().filter_map(record_prefix);
    let prefix = keys.next()?;
    if prefix.len() < 3 || keys.next().is_some() {
        return None;
    }
    let mut sources = tools
        .filter_map(|t| t.name.split_once('.').map(|(s, _)| s))
        .filter(|s| s.to_ascii_lowercase().starts_with(prefix));
    let first = sources.next()?;
    sources.all(|s| s == first).then_some(first)
}

// A longer Han compound can qualify an already matching resource. A
// two-character fragment alone cannot introduce a result. In longer phrases,
// an interior match must come from the explicitly configured aliases.
fn compound_matches(word: &str, description: &str, aliases: &[String]) -> bool {
    if word.chars().count() < 3 || !word.chars().all(|c| ('一'..='鿿').contains(&c)) {
        return false;
    }
    let prefix = &word[..word.char_indices().nth(2).unwrap().0];
    let suffix = &word[word.char_indices().rev().nth(1).unwrap().0..];
    description.contains(prefix)
        || description.contains(suffix)
        || aliases
            .iter()
            .any(|a| a.chars().nth(1).is_some() && word.contains(a))
}

fn rank(tool: &Tool, query: &str) -> u32 {
    let name = tool.name.to_lowercase();
    if query.is_empty() {
        return 1;
    }
    if name == query {
        return 100;
    }
    let aliases: Vec<_> = tool
        .meta
        .as_ref()
        .and_then(|m| m.0.get("gatefinch/aliases"))
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .map(str::to_lowercase)
        .collect();
    if aliases.iter().any(|a| a == query) {
        return 90;
    }
    // A fragment of a description, alias or longer verb is not a write request.
    // Apply this before every substring, inflection and compound fallback.
    if declared_write(tool) {
        return if terms::explicit_write(&name, &aliases, query) {
            80
        } else {
            0
        };
    }
    if terms::literal(&name, query) {
        return 80;
    }
    if aliases.iter().any(|a| terms::literal(a, query)) {
        return 70;
    }
    let description = tool.description.as_deref().unwrap_or("").to_lowercase();
    if terms::literal(&description, query) {
        return 60;
    }
    // Preserve literal tool matches above. For natural-language fallback, a
    // record key such as ABC-123 is a lookup argument, not a capability.
    let words = query
        .split_whitespace()
        .filter(|word| record_prefix(word).is_none())
        .flat_map(|word| word.split(|c: char| !c.is_alphanumeric()))
        .filter(|s| !s.is_empty());
    let mut score = 0;
    let mut variants = 0;
    let mut partial = 0;
    let mut missed = 0;
    let mut hits = 0;
    for word in words {
        if terms::by_name(&name, word) {
            score += 4;
        } else if aliases.iter().any(|a| terms::literal(a, word)) {
            score += 3;
        } else if terms::literal(&description, word) {
            score += 1;
        } else if terms::variant(&name, &aliases, word) {
            variants += 1;
            continue;
        } else if compound_matches(word, &description, &aliases) {
            partial += 1;
            continue;
        } else {
            missed += 1;
            continue;
        }
        hits += 1;
    }
    if hits == 0 {
        return 0;
    }
    // Give a grammatical variant less weight than a name or configured alias.
    hits += variants;
    score += 2 * variants;
    // Prefer complete matches. Tolerate qualifiers only when at least half the
    // terms matched, including a resource or alias (not just description text).
    if hits > 0 && missed == 0 && partial == 1 {
        COMPLETE
    } else if missed == 0 && partial == 0 && hits > 0 {
        COMPLETE + score.min(25)
    } else if missed + partial <= hits && score >= 3 {
        score.min(COMPLETE - 1)
    } else {
        0
    }
}

// Annotations help discovery only. Absence of a warning never proves read-only.
fn declared_write(tool: &Tool) -> bool {
    tool.annotations.as_ref().is_some_and(|hints| {
        hints.destructive_hint == Some(true) || hints.read_only_hint == Some(false)
    })
}

fn describe(tool: &Tool, mut row: Value) -> Value {
    if declared_write(tool) {
        row["may_write"] = json!(true);
    }
    row
}

// Keep discovery small. Never include schema examples or defaults, or
// present a partial required list when a field is malformed or too long.
fn summary(tool: &Tool) -> Value {
    let description: String = tool
        .description
        .as_deref()
        .unwrap_or("")
        .chars()
        .take(140)
        .collect();
    let mut row = json!({"name": tool.name, "description": description});
    if let Some(fields) = tool.input_schema.get("required").and_then(Value::as_array)
        && (1..=6).contains(&fields.len())
        && fields.iter().all(|field| {
            field.as_str().is_some_and(|s| {
                s.len() <= 48
                    && gatefinch_core::runtime::valid_name(s)
                    && tool
                        .input_schema
                        .get("properties")
                        .and_then(|p| p.get(s))
                        .is_some()
            })
        })
    {
        row["required"] = Value::Array(fields.clone());
    }
    describe(tool, row)
}

impl Search {
    pub fn render(self, tools: &[Tool]) -> Response {
        let limit = self.limit.unwrap_or(5);
        // These are search terms. Only source is a namespace filter and it
        // is applied before exact-schema lookup, ranking and tie-breaking.
        let mut terms = Vec::with_capacity(3);
        for keyword in [self.resource, self.action].into_iter().flatten() {
            if keyword.trim().is_empty() || keyword.chars().count() > 128 {
                return invalid();
            }
            terms.push(keyword);
        }
        if let Some(query) = self.query {
            terms.push(query);
        }
        let query = terms.join(" ").trim().to_lowercase();
        if !(1..=10).contains(&limit)
            || query.chars().count() > 512
            || self.name.as_ref().is_some_and(|n| n.len() > 128)
        {
            return invalid();
        }
        let visible = tools.iter().filter(|t| {
            self.source
                .as_ref()
                .is_none_or(|s| t.name.split_once('.').is_some_and(|(n, _)| n == s))
        });
        if let Some(name) = self.name {
            // A client may supply both fields. Resolve an exact authorized name
            // first, otherwise search only the already-filtered directory.
            if let Some(t) = visible.clone().find(|t| t.name == name) {
                return Response::structured(describe(
                    t,
                    json!({"name":t.name,"description":t.description,"inputSchema":t.input_schema}),
                ));
            }
            if query.is_empty() {
                return Response::structured(json!({"matches":[],"total":0}));
            }
        }
        let hint = source_hint(&query, visible.clone());
        let mut matches: Vec<_> = visible
            .filter_map(|t| {
                let score = rank(t, &query);
                let preferred = hint.is_some_and(|s| {
                    t.name
                        .split_once('.')
                        .is_some_and(|(source, _)| source == s)
                });
                (score > 0).then_some((std::cmp::Reverse((score, preferred)), t))
            })
            .collect();
        // Suppress action-only alternatives when the resource and action
        // both match. They can send the next step to an unrelated tool.
        let complete = matches
            .iter()
            .any(|(std::cmp::Reverse((score, _)), _)| *score >= COMPLETE);
        if complete {
            matches.retain(|(std::cmp::Reverse((score, _)), _)| *score >= COMPLETE);
        }
        matches.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.name.cmp(&b.1.name)));
        let total = matches.len();
        if total == 0 {
            return Response::structured(json!({"matches":[],"total":0,"truncated":false,
                "hint":"Use resource and action keywords in query. Remove IDs. Omit source unless you know its exact name."}));
        }
        let ambiguous = !query.is_empty() && total > limit && matches[0].0 == matches[limit].0;
        let rows: Vec<_> = matches
            .into_iter()
            .take(limit)
            .map(|(_, t)| summary(t))
            .collect();
        let mut result = json!({"matches":rows,"total":total,"truncated":total>limit});
        if !complete && !query.is_empty() {
            result["partial"] = json!(true);
            result["hint"] = json!(
                "Partial keyword matches only. Refine the resource and action before calling run. Never substitute a different operation."
            );
        } else if ambiguous {
            result["hint"] = json!(
                "Several tools tie. If your resource is missing, search again with its full resource type and action instead of a record ID."
            );
        }
        Response::structured(result)
    }
}

#[cfg(test)]
mod tests;
