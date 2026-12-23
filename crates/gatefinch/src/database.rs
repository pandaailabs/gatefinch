//! Parameterized statements over explicitly exported tables and columns.
use crate::common::*;
use async_trait::async_trait;
use gatefinch_core::{dispatch::TransportFailure, runtime::Backend};
use mysql_async::{Opts, OptsBuilder, Pool, Row, SslOpts, Value as Param, prelude::Queryable};
use rmcp::model::{CallToolResult, JsonObject, Tool};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Table {
    primary_key: String,
    columns: Vec<String>,
}

fn ident(s: &str) -> bool {
    !s.is_empty() && s.len() <= 64 && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
}
fn quoted(s: &str) -> String {
    format!("`{s}`")
}

fn param(v: &Value) -> Option<Param> {
    match v {
        Value::String(s) if s.len() <= 4096 => Some(Param::Bytes(s.as_bytes().to_vec())),
        Value::Number(n) => n
            .as_i64()
            .map(Param::Int)
            .or_else(|| n.as_u64().map(Param::UInt)),
        Value::Bool(b) => Some(Param::Int(i64::from(*b))),
        Value::Null => Some(Param::NULL),
        _ => None,
    }
}

pub struct Database {
    pool: Pool,
    tables: BTreeMap<String, Table>,
    write: bool,
}
struct Statement {
    sql: String,
    params: Vec<Param>,
    limit: usize,
}

impl Database {
    pub fn new(
        raw: &str,
        tables: BTreeMap<String, Table>,
        write: bool,
    ) -> Result<Self, ConfigError> {
        let url = parse_url(raw, &["mysql"])?;
        let opts = Opts::from_url(raw).map_err(|_| "invalid MySQL endpoint")?;
        if opts.db_name().is_none_or(|d| !ident(d)) || tables.is_empty() {
            return Err("MySQL requires a database and tables");
        }
        for (name, t) in &tables {
            if !ident(name)
                || !t.columns.contains(&t.primary_key)
                || t.columns.len() > 32
                || t.columns.iter().any(|s| !ident(s))
                || t.columns
                    .iter()
                    .map(|c| c.to_ascii_lowercase())
                    .collect::<BTreeSet<_>>()
                    .len()
                    != t.columns.len()
            {
                return Err("invalid MySQL table, key or columns");
            }
        }
        let mut opts = OptsBuilder::from_opts(opts).prefer_socket(false);
        if !local(&url) {
            opts = opts.ssl_opts(SslOpts::default());
        }
        Ok(Self {
            pool: Pool::new(opts),
            tables,
            write,
        })
    }

    fn statement(&self, name: &str, args: &JsonObject) -> Option<Statement> {
        let table = field(args, "table")?;
        let t = self.tables.get(table)?;
        let table = quoted(table);
        let pk = quoted(&t.primary_key);
        let mut params = Vec::new();
        let mut limit = 0;
        let key = || {
            let value = args.get("key")?;
            if !matches!(value, Value::Number(_) | Value::String(_)) {
                return None;
            }
            param(value)
        };
        let sql = match name {
            "query"
                if args
                    .keys()
                    .all(|k| matches!(k.as_str(), "table" | "key" | "limit")) =>
            {
                limit = args
                    .get("limit")
                    .unwrap_or(&json!(10))
                    .as_u64()?
                    .try_into()
                    .ok()?;
                if !(1..=50).contains(&limit) {
                    return None;
                }
                let condition = if args.contains_key("key") {
                    params.push(key()?);
                    format!(" WHERE {pk} = ?")
                } else {
                    String::new()
                };
                let projection = t
                    .columns
                    .iter()
                    .map(|c| {
                        format!(
                            "LEFT(CAST({} AS CHAR CHARACTER SET utf8mb4), 1025)",
                            quoted(c)
                        )
                    })
                    .collect::<Vec<_>>()
                    .join(",");
                format!(
                    "SELECT {projection} FROM {table}{condition} ORDER BY {pk} LIMIT {}",
                    limit + 1
                )
            }
            "delete" if self.write && args.len() == 2 => {
                params.push(key()?);
                format!("DELETE FROM {table} WHERE {pk} = ? LIMIT 1")
            }
            "insert" | "update" if self.write => {
                let values = args.get("values")?.as_object()?;
                let insert = name == "insert";
                if values.is_empty() || args.len() != if insert { 2 } else { 3 } {
                    return None;
                }
                let mut fields = vec![];
                for (col, value) in values {
                    if !t.columns.contains(col) || (!insert && *col == t.primary_key) {
                        return None;
                    }
                    params.push(param(value)?);
                    fields.push(if insert {
                        quoted(col)
                    } else {
                        format!("{} = ?", quoted(col))
                    });
                }
                let columns = fields.join(",");
                if insert {
                    let marks = vec!["?"; fields.len()].join(",");
                    format!("INSERT INTO {table} ({columns}) VALUES ({marks})")
                } else {
                    params.push(key()?);
                    format!("UPDATE {table} SET {columns} WHERE {pk} = ? LIMIT 1")
                }
            }
            _ => return None,
        };
        Some(Statement { sql, params, limit })
    }

    async fn execute(
        &self,
        name: &str,
        args: &JsonObject,
        stmt: Statement,
    ) -> mysql_async::Result<CallToolResult> {
        let table = field(args, "table").unwrap();
        let layout = &self.tables[table];
        let mut conn = self.pool.get_conn().await?;
        if matches!(name, "update" | "delete") {
            let keys:Vec<(String,String)>=conn.exec(
                "SELECT COLUMN_NAME,DATA_TYPE FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=? AND COLUMN_KEY='PRI'",
                (table,)).await?;
            if keys.len() != 1 || keys[0].0 != layout.primary_key {
                return Ok(error("schema_mismatch"));
            }
            let key = &args["key"];
            let valid = match keys[0].1.as_str() {
                "tinyint" | "smallint" | "mediumint" | "int" | "bigint" => {
                    key.is_i64() || key.is_u64()
                }
                "char" | "varchar" => key.is_string(),
                _ => false,
            };
            if !valid {
                return Ok(error("invalid_arguments"));
            }
        }
        if name != "query" {
            conn.exec_drop(stmt.sql, stmt.params).await?;
            return Ok(CallToolResult::structured(
                json!({"affected_rows":conn.affected_rows()}),
            ));
        }
        let rows: Vec<Row> = conn.exec(stmt.sql, stmt.params).await?;
        let mut truncated = rows.len() > stmt.limit;
        let mut data = vec![];
        for row in rows.into_iter().take(stmt.limit) {
            let mut record = JsonObject::new();
            for (col, value) in layout.columns.iter().zip(row.unwrap()) {
                let value = match value {
                    Param::NULL => Value::Null,
                    Param::Bytes(b) => {
                        let s = String::from_utf8_lossy(&b);
                        truncated |= s.chars().count() > 1024;
                        Value::String(s.chars().take(1024).collect())
                    }
                    _ => return Ok(error("schema_mismatch")),
                };
                record.insert(col.clone(), value);
            }
            data.push(record);
        }
        Ok(CallToolResult::structured(
            json!({"rows":data,"truncated":truncated}),
        ))
    }
}

#[async_trait]
impl Backend for Database {
    fn tools(&self) -> Vec<Tool> {
        let table = json!({"type":"string","enum":self.tables.keys().collect::<Vec<_>>()});
        let key = json!({"type":["string","integer"]});
        let values = json!({"type":"object","minProperties":1,"additionalProperties":{"type":["string","integer","boolean","null"]}});
        let mut tools = vec![
            tool(
                "schema",
                "List configured tables, columns and primary keys.",
                json!({}),
                &[],
                false,
            ),
            tool(
                "query",
                "Read rows as strings or null. Optionally filter by primary key.",
                json!({"table":table,"key":key,"limit":{"type":"integer","minimum":1,"maximum":50}}),
                &["table"],
                false,
            ),
        ];
        if self.write {
            tools.push(tool(
                "insert",
                "Insert one row.",
                json!({"table":table,"values":values}),
                &["table", "values"],
                true,
            ));
            tools.push(tool(
                "update",
                "Change one row by primary key.",
                json!({"table":table,"key":key,"values":values}),
                &["table", "key", "values"],
                true,
            ));
            tools.push(tool(
                "delete",
                "Delete one row by primary key.",
                json!({"table":table,"key":key}),
                &["table", "key"],
                true,
            ));
        }
        tools
    }

    async fn call(
        &self,
        name: &str,
        args: JsonObject,
        _deadline: tokio::time::Instant,
    ) -> Result<CallToolResult, TransportFailure> {
        if name == "schema" && args.is_empty() {
            let schema: JsonObject = self
                .tables
                .iter()
                .map(|(k, v)| {
                    (
                        k.clone(),
                        json!({"primary_key":v.primary_key,"columns":v.columns}),
                    )
                })
                .collect();
            return Ok(CallToolResult::structured(json!({"tables":schema})));
        }
        let Some(stmt) = self.statement(name, &args) else {
            return Ok(error("invalid_arguments"));
        };
        match self.execute(name, &args, stmt).await {
            Ok(out) => Ok(out),
            Err(mysql_async::Error::Server(e)) => Ok(error(match e.code {
                1044 | 1045 | 1142 | 1143 => "permission_denied",
                1054 | 1146 => "schema_mismatch",
                1062 => "conflict",
                1048 | 1264 | 1366 | 1406 => "invalid_arguments",
                _ => "tool_error",
            })),
            Err(_) => Err(TransportFailure),
        }
    }
}
