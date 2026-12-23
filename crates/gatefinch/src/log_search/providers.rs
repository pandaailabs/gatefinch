use super::{Options, Query, Search};
use serde_json::{Value, json};

const MAX_RESPONSE: u64 = 1_048_576;

fn logql(options: &Options, q: &Query) -> String {
    let input = &q.input;
    let mut query = format!("{{{}={}}}", options.service(), json!(input.service));
    if let Some(phrase) = &input.phrase {
        query.push_str(&format!(" |= {}", json!(phrase)));
    }
    // Only filtered queries require JSON. Unfiltered searches include text lines.
    if input.level.is_some() || input.trace_id.is_some() {
        query.push_str(&format!(
            " | json gf_level={}, gf_trace={} | __error__=\"\"",
            json!(options.level()),
            json!(options.trace())
        ));
        for (key, value) in [("gf_level", &input.level), ("gf_trace", &input.trace_id)] {
            if let Some(value) = value {
                query.push_str(&format!(" | {key}={}", json!(value)));
            }
        }
    }
    query
}

fn search_body(options: &Options, q: &Query) -> Value {
    let time = options.timestamp();
    let mut filter = vec![
        json!({"term":{(options.service()):q.input.service}}),
        json!({"range":{(time):{"gte":q.start,"lte":q.end,"format":"epoch_millis"}}}),
    ];
    for (key, value) in [
        (options.level(), &q.input.level),
        (options.trace(), &q.input.trace_id),
    ] {
        if let Some(value) = value {
            filter.push(json!({"term":{(key):value}}));
        }
    }
    if let Some(value) = &q.input.phrase {
        filter.push(json!({"match_phrase":{(options.message()):value}}));
    }
    let source = [
        time,
        options.service(),
        options.level(),
        options.trace(),
        options.message(),
    ]
    .map(super::result::source_name);
    json!({"size":q.limit+1,"track_total_hits":false,"sort":[{(time):"desc"}],
           "_source":source,"query":{"bool":{"filter":filter}}})
}

fn network_error(e: reqwest::Error) -> &'static str {
    if e.is_timeout() {
        "timeout"
    } else {
        "unavailable"
    }
}

impl Search {
    pub(super) async fn fetch(&self, q: &Query) -> Result<Value, &'static str> {
        let request = if self.options.loki() {
            self.client.get(self.url.clone()).query(&[
                ("query", logql(&self.options, q)),
                ("direction", "backward".into()),
                ("limit", (q.limit + 1).to_string()),
                ("start", (q.start * 1_000_000).to_string()),
                ("end", ((q.end + 1) * 1_000_000).to_string()),
            ])
        } else {
            self.client
                .post(self.url.clone())
                .json(&search_body(&self.options, q))
        };
        let mut response = request.send().await.map_err(network_error)?;
        match response.status().as_u16() {
            200 => (),
            400 => return Err("schema_mismatch"),
            401 | 403 => return Err("permission_denied"),
            404 => return Err("not_found"),
            408 | 504 => return Err("timeout"),
            413 => return Err("output_limit"),
            429 => return Err("rate_limited"),
            _ => return Err("unavailable"),
        }
        if response.content_length().is_some_and(|n| n > MAX_RESPONSE) {
            return Err("output_limit");
        }
        let mut bytes = vec![];
        while let Some(chunk) = response.chunk().await.map_err(network_error)? {
            if bytes.len() + chunk.len() > MAX_RESPONSE as usize {
                return Err("output_limit");
            }
            bytes.extend_from_slice(&chunk);
        }
        serde_json::from_slice(&bytes).map_err(|_| "schema_mismatch")
    }
}
