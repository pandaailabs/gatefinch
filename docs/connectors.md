# 哪些 MCP 能力值得内置

判断方法很直接。团队已有数据库或日志平台，安装 Gateway 后，只加配置和凭据就能查，算内置连接器。还要单独部署、升级或订阅 MCP 服务的，列在外接服务里。客户端协议、登录和工具发现单独说明。示例工单、构建与本地文件只用于演示。

## 同类项目的做法

| 官方资料 | 交付方式 | Gatefinch 可以借鉴的做法 |
| --- | --- | --- |
| [ToolHive 目录](https://docs.stacklok.com/toolhive/concepts/registries)和[架构](https://docs.stacklok.com/toolhive/concepts/architecture) | 内置目录记录镜像或远程地址、环境变量和权限，虚拟 MCP 服务聚合与筛选工具 | 外接示例写清运行方式、依赖、凭据范围和实测版本，第三方程序进程隔离 |
| [IBM ContextForge](https://ibm.github.io/mcp-context-forge/latest/manage/catalog/) | YAML 定义可注册的服务目录。管理员可按需注册服务 | 区分管理员能配置的服务和成员能调用的工具。每次调用重新鉴权 |
| [Docker Dynamic MCP](https://docs.docker.com/ai/mcp-catalog-and-toolkit/dynamic-mcp/) | 网关提供 `mcp-find`、`mcp-add`、`mcp-config-set`、`mcp-remove` 等管理工具，按需加入服务 | Sidecar 搜索已授权的业务工具。团队成员不通过工具自行安装服务或修改凭据 |
| [MCPHub](https://github.com/samanhappy/mcphub) | Smart Routing 用向量语义搜索发现工具 | 先用描述和操作别名验证检索命中率，保留无需向量服务的部署方式 |
| [Kong AI MCP Proxy](https://developer.konghq.com/plugins/ai-mcp-proxy/) | 企业插件能代理现有 MCP、聚合工具、把 REST API 转为 MCP | 代理已有协议和新增业务适配器分开说明。首版暂缓通用 REST 转换 |
| [Google MCP Toolbox](https://mcp-toolbox.dev/documentation/introduction/) | 数据库专用 MCP 服务提供通用预置工具和自定义业务工具 | 数据源连接复用，权限缩到操作和资源。首版只开放结构化参数 |
| [Bytebase DBHub](https://github.com/bytebase/dbhub) | 用 `search_objects` 逐步发现表、列和索引，通过 `execute_sql` 查询，支持只读、行数上限和超时 | 用 `db.schema` 发现获准的表和列，`db.query` 接受结构化条件。生产连接使用数据库只读账号 |
| [Grafana MCP](https://github.com/grafana/mcp-grafana) | 专用 MCP 服务支持 Loki 查询、行数和字节限制、截断提示及可选查询成本保护 | 先发现可见范围，后按条件查询。按行数和字节双重限量。当前没有后端扫描量预估 |
| [AWS CloudWatch MCP](https://awslabs.github.io/mcp/servers/cloudwatch-mcp-server) | `describe_log_groups` 查找日志组，`analyze_log_group` 分析异常、消息和错误模式 | 在后端聚合高频错误，按需取少量样本。服务范围和时间窗沿用查询权限 |

目录数量和进程内实现数量应分开报告。前五项侧重网关，后四项提供业务工具的设计参考。表格只比较公开文档描述的交付方式，未对这些产品实测跑分。

## 首版范围

| 类别 | 当前选择 | 边界 |
| --- | --- | --- |
| 进程内 | [MySQL 和 Redis](../examples/dev.yaml) | 生产只读。开发与测试显式开写，限定主键、表或键前缀，调用还需匹配角色 |
| 进程内 | [集中日志](logs.md) | 一套 services 和 query 覆盖 Loki、Elasticsearch 和 OpenSearch。只读、限定服务，拒绝原始查询 |
| 外接 | [已有 MCP 服务](../examples/remote.yaml) | 管理员声明允许工具，通过 Streamable HTTP 接入。复杂厂商 API、专属查询语言和独立授权优先走这条路径 |
| 客户端 | [直连和 Sidecar](../README.md) | 走相同的权限与审计。协议或发现机制不计入内置业务工具数量 |

## 下一项怎么选

建议优先补齐日志排障。典型问题是「checkout 最近 15 分钟哪类错误最多？给两条样本」。现有 `logs.query` 返回最近的匹配事件，`sample_levels` 只描述本次返回的样本。不能根据这几条记录推断整段时间的总数或排名。

候选工具 `logs.summary` 沿用服务白名单，在后端按管理员映射的错误码或异常类型统计，再用 `logs.query` 取样。验收要覆盖高频错误未出现在最新一页、缺少分组字段、超出扫描预算和不完整分片。无法验证完整性时明确标注范围或拒绝出具排名。该工具尚未实现。

候选功能先验证团队的高频任务、现有部署覆盖和权限粒度。若能通过稳定的结构化参数限定资源、限制输出、记录结果并验证超时无重复写入，才考虑纳入单进程。每项需给出最小配置、真实隔离后端测试、越权零请求和故障隔离证据。

优先评估 PostgreSQL 能否复用现有单表查询和受控写入。首版尚未实现。GitHub、GitLab、Jira 等先采用独立 MCP，避免网关跟随每家厂商的权限、API 变更和版本周期。暂不引入插件市场、任意动态库或在网关内安装第三方代码。
