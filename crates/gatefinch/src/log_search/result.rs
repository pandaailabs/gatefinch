use super::{Options, Query, identifier};
use rmcp::model::CallToolResult;
use serde_json::{Value, json};
use std::collections::BTreeMap;

const BAD: &str = "schema_mismatch";
type Parsed<T> = Result<T, &'static str>;

pub(super) fn source_name(field: &str) -> &str {
    field.strip_suffix(".keyword").unwrap_or(field)
}
fn field<'a>(v: &'a Value, key: &str) -> Option<&'a Value> {
    let key = source_name(key);
    v.get(key)
        .or_else(|| key.split('.').try_fold(v, |item, key| item.get(key)))
}

fn message(raw: &str) -> (String, bool) {
    let lower = raw.to_ascii_lowercase();
    if [
        "authorization",
        "bearer ",
        "cookie",
        "token",
        "password",
        "passwd",
        "api_key",
        "api-key",
        "apikey",
        "secret",
        "private key",
        "://",
    ]
    .iter()
    .any(|word| lower.contains(word))
    {
        return ("[redacted]".into(), true);
    }
    let short: String = raw
        .chars()
        .take(512)
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect();
    let clipped = short.len() < raw.len();
    (short, clipped)
}

struct Event {
    order: u64,
    level: Option<String>,
    trace: Option<String>,
    body: String,
    shortened: bool,
}
impl Event {
    fn new(o: &Options, q: &Query, order: u64, object: &Value, raw: Option<&str>) -> Parsed<Self> {
        let level = field(object, o.level()).and_then(Value::as_str);
        let trace = field(object, o.trace()).and_then(Value::as_str);
        if !(q.start..=q.end).contains(&(order / 1_000_000))
            || q.input
                .level
                .as_deref()
                .is_some_and(|wanted| Some(wanted) != level)
            || q.input
                .trace_id
                .as_deref()
                .is_some_and(|wanted| Some(wanted) != trace)
        {
            return Err(BAD);
        }
        let text = field(object, o.message())
            .and_then(Value::as_str)
            .or(raw)
            .ok_or(BAD)?;
        let (body, shortened) = message(text);
        Ok(Self {
            order,
            level: level
                .filter(|s| identifier(s) && s.len() <= 32)
                .map(str::to_owned),
            trace: trace.filter(|s| identifier(s)).map(str::to_owned),
            body,
            shortened,
        })
    }
}

fn loki(o: &Options, q: &Query, data: &Value) -> Parsed<Vec<Event>> {
    if data["status"] != "success" || data["data"]["resultType"] != "streams" {
        return Err(BAD);
    }
    let mut events = Vec::new();
    for stream in data["data"]["result"].as_array().ok_or(BAD)? {
        if stream["stream"][o.service()] != q.input.service {
            return Err(BAD);
        }
        for pair in stream["values"].as_array().ok_or(BAD)? {
            if events.len() > q.limit {
                return Err(BAD);
            }
            let order = pair[0].as_str().and_then(|s| s.parse().ok()).ok_or(BAD)?;
            let line = pair[1].as_str().ok_or(BAD)?;
            let parsed = serde_json::from_str::<Value>(line).unwrap_or(Value::Null);
            let fallback = if parsed.is_object() {
                Some("[message field missing]")
            } else {
                Some(line)
            };
            events.push(Event::new(o, q, order, &parsed, fallback)?);
        }
    }
    Ok(events)
}

fn indexed(o: &Options, q: &Query, data: &Value) -> Parsed<Vec<Event>> {
    if data["timed_out"].as_bool().ok_or(BAD)? {
        return Err("timeout");
    }
    if data["_shards"]["failed"].as_u64().ok_or(BAD)? != 0 || data["terminated_early"] == true {
        return Err("unavailable");
    }
    let hits = data["hits"]["hits"].as_array().ok_or(BAD)?;
    if hits.len() > q.limit + 1 {
        return Err(BAD);
    }
    hits.iter()
        .map(|hit| {
            let source = &hit["_source"];
            if field(source, o.service()).and_then(Value::as_str) != Some(&q.input.service) {
                return Err(BAD);
            }
            let time = field(source, o.timestamp()).ok_or(BAD)?;
            let ms = time
                .as_u64()
                .or_else(|| {
                    let parsed = chrono::DateTime::parse_from_rfc3339(time.as_str()?).ok()?;
                    parsed.timestamp_millis().try_into().ok()
                })
                .ok_or(BAD)?;
            Event::new(o, q, ms.checked_mul(1_000_000).ok_or(BAD)?, source, None)
        })
        .collect()
}

pub(super) fn normalize(o: &Options, q: &Query, data: &Value) -> Parsed<CallToolResult> {
    let mut rows = if o.loki() {
        loki(o, q, data)?
    } else {
        indexed(o, q, data)?
    };
    rows.sort_by_key(|e| std::cmp::Reverse(e.order));
    let mut truncated = rows.len() > q.limit;
    let mut events = vec![];
    let mut levels = BTreeMap::new();
    // rmcp sends both structuredContent and an escaped JSON text copy.
    // Reserve space for the envelope and per-level counters.
    let mut budget = 14500;
    for e in rows.into_iter().take(q.limit) {
        let item = json!({"timestamp_ms":e.order/1_000_000,"level":e.level,"trace_id":e.trace,"message":e.body,"shortened":e.shortened});
        let encoded = item.to_string();
        let size = encoded.len() + json!(encoded).to_string().len() + 96;
        if size > budget {
            truncated = true;
            break;
        }
        budget -= size;
        *levels
            .entry(e.level.unwrap_or_else(|| "unknown".into()))
            .or_insert(0usize) += 1;
        events.push(item);
    }
    Ok(CallToolResult::structured(json!({
        "service":q.input.service,"start_ms":q.start,"end_ms":q.end,
        "count":events.len(),"sample_levels":levels,"events":events,"truncated":truncated,
        "next_action":if truncated{"narrow_time_range_or_add_filters"}else{"none"}
    })))
}
