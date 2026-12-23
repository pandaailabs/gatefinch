# 集中式日志查询

一个进程内连接器直接查询现有日志平台，使用同一套只读工具和权限。每个数据源绑定一个平台地址、一个服务白名单和一套凭据。团队可以同时配置多个数据源，例如 `test_logs`、`prod_logs`。分别授权，避免不同角色共用过宽的白名单。

## 先接一个数据源

选用 [Loki](../examples/logs.yaml) 或 [Elasticsearch / OpenSearch](../examples/indexed-logs.yaml) 的配置。修改地址、服务名和字段。地址可带反向代理前缀，省略 API 路径。仅回环允许 HTTP，禁止内联凭据、URL 查询参数和重定向。

示例使用本地 stdio 身份。从服务端的凭据管理器向环境变量 `GATEFINCH_LOG_AUTH` 注入完整的 Authorization 值，支持对应后端接受的 Basic、Bearer 或 ApiKey。只授予目标数据源的读取权限。无鉴权的隔离实例可省略 `authorization_env`。仅在 Loki 开启多租户时设置 `tenant`。运行 `./target/debug/gatefinch examples/logs.yaml --check` 检查配置。此步骤不探测网络。团队部署将示例中的成员替换为 [OIDC 主体](../examples/team/README.md)。

使用 Sidecar 时，可搜索产品名和动作，例如 `{"resource":"Loki","action":"查询日志"}`。示例配置提供中英文别名。把 Elasticsearch 示例切换到 OpenSearch 时，同步将两条英文别名里的产品名改为 OpenSearch。多个实例使用同一产品时，用 `source` 指定具体的来源名称。

1. 调用 `logs.services`，参数为 `{}`。返回当前数据源允许查询的服务名，最多 100 个，名称合计最多 6000 字节。不会枚举整个集群。
2. 调用 `logs.query`，例如 `{"service":"checkout","level":"ERROR","since_minutes":15,"limit":5}`。
3. 对一次请求继续排查时，使用 `{"service":"checkout","trace_id":"test-trace","since_minutes":30}`。移除级别过滤可以看到同一请求的其他日志。

`service` 必填。默认查最近 15 分钟，最长 1440 分钟，`end_ms` 可指定过去的 Unix 毫秒时间。默认取 10 条，最多 50 条。级别和追踪 ID 精确匹配，区分大小写。`phrase` 最长 128 字符。调用者无法覆盖索引、租户、字段、后端地址或提交原始查询。

返回的 `events` 按时间倒序，包含毫秒时间、级别、追踪 ID、消息和缩短标记。`count` 与 `sample_levels` 只统计已返回的样本。查询额外获取 1 条以检查截断。出现 `truncated` 时，缩短时间窗或增加过滤条件。相同时间戳的记录可能有多条，时间窗不能保证无损翻页。

## 后端差异

| 选项 | Loki | Elasticsearch / OpenSearch |
| --- | --- | --- |
| 请求 | [query_range](https://grafana.com/docs/loki/latest/reference/loki-http-api/) | [Elasticsearch Search](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-search) 和 [OpenSearch Search](https://docs.opensearch.org/latest/api-reference/search-apis/search/) |
| 服务范围 | 指定单一流标签，默认 `service_name` | 指定索引或带末尾通配符的前缀。默认精确字段为 `service.name` |
| 时间 | 流事件的纳秒时间 | 默认 `@timestamp`，源值为 RFC 3339 或 Unix 毫秒 |
| 级别、追踪、消息 | JSON 顶层 `level`、`trace_id`、`message`。纯文本支持时间与短语查询 | 默认 `log.level`、`trace.id`、`message`。精确匹配字段使用 keyword 映射，支持 `.keyword` 子字段 |
| 短语 | 在原始日志行做字面子串匹配 | 在消息字段执行 `match_phrase`，分析器会影响结果 |

Loki 的级别和追踪过滤要求 JSON 行。仅存放在标签或结构化元数据中的级别、追踪 ID 暂不支持。搜索引擎必须启用上述字段的 `_source`。分片失败、服务不匹配或结果结构异常会返回错误。使用带环境和租户隔离的只读身份，先在采集端脱敏。消息中常见凭据标记会触发整条遮盖，其他敏感内容仍可能存在。返回文本一律视为不可信数据。

默认工具响应上限 16 KiB，预算包含 MCP 文本副本。单条消息最多 512 字符，上游响应超过 1 MiB 会拒绝。配置更小的 `max_bytes` 时，仍可能收到 `output_limit`。请缩小范围。禁止自动重试。服务白名单、字段映射和角色可以热更新，修改进程环境变量需重启。

## 设计参考

[连接器选型对比](connectors.md)记录了网关和专用 MCP 的交付方式。日志查询参考 [Grafana MCP](https://github.com/grafana/mcp-grafana) 的查询范围发现和结果预算。Gatefinch 将发现范围限制为管理员配置的服务，保留统一的结构化查询参数。

[OTLP](https://opentelemetry.io/docs/specs/otlp/) 负责遥测数据传输，查询仍须适配存储端。需要异步查询的 [CloudWatch Logs Insights](https://docs.aws.amazon.com/AmazonCloudWatchLogs/latest/APIReference/API_StartQuery.html) 等平台暂未内置。已部署厂商 MCP 的团队可通过[外接服务](../examples/remote.yaml)保留专有查询功能。

## 复验

先运行 `cargo build --workspace --locked`。模拟测试验证拒绝请求、错误分类和热更新。真实后端脚本要求本机已有对应可执行文件，使用全新临时目录和回环端口，自动写入合成数据并结束子进程。仅使用专供测试的全新解压目录和默认配置，不要指向正在使用的安装目录。

```sh
python3 tests/log_search.py
python3 tests/log_live.py loki /path/to/loki
python3 tests/log_live.py elasticsearch /path/to/elasticsearch/bin/elasticsearch
python3 tests/log_live.py opensearch /path/to/opensearch/bin/opensearch
```

### 同时验证三种后端

[联调脚本](../tests/log_stack.py)从两个配置示例读取字段和别名，使用新启动的三个本地进程、临时目录和合成身份。每个后端都有独立的查询计数器。脚本会撤回并恢复日志查询权限，停止自己启动的 Loki，再切换到新实例。无需提供已有集群的地址或凭据。

在隔离 Linux 环境中以普通用户运行，准备 Python 3.11 或更高版本、PyYAML 和三套全新解压的测试程序。Gateway 与 Sidecar 默认取自 `target/debug`。复测候选程序时，在独立副本中按[Linux 候选包回归](acceptance.md#rc14-linux-候选包回归)放置解包后的两个程序。将下列变量分别设为可执行文件的绝对路径。

```sh
python3 -B tests/log_stack.py --loki "$LOKI" \
  --elasticsearch "$ELASTICSEARCH" --opensearch "$OPENSEARCH"
```

运行 `python3 -B tests/check_log_stack.py` 可离线核对[已记录的两轮结果](acceptance.md#rc14-三种日志后端同时接入)。复测带鉴权的托管服务需要独立环境，以上脚本只访问回环地址。
