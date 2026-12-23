# 团队登录、直连 MCP 与 Sidecar

这个版本使用同一个 Gateway 二进制。团队模式只在回环地址监听 HTTP，由同机反向代理提供对外的 HTTPS 域名。管理员在 YAML 中选择一个身份提供方。已经接入的独立 MCP 服务与内置连接器共用授权逻辑，无需增加身份代理服务。

## 配置身份提供方

先选一份模板，使用自己的组织、域名和应用注册信息替换示例值。演示域名无法用于真实登录。

| 模板 | 配置和准入条件 |
| --- | --- |
| [Google Workspace](google.yaml) | 在 [Google OIDC 文档](https://developers.google.com/identity/openid-connect/openid-connect) 所述的 Web 应用中配置回调。仅允许签发方和已验签的 hd 匹配指定组织域的账号。个人账号即使邮箱相似也会被拒绝 |
| [Microsoft Entra ID](entra.yaml) | 使用单租户应用。将模板中两处租户 UUID 一起替换。要求 v2.0 签发方和 [tid 声明](https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference) 同时匹配 |
| [Keycloak](keycloak.yaml) | 使用指定 [Realm 的 OIDC 端点](https://www.keycloak.org/securing-apps/oidc-layers)。应用启用授权码流程及客户端身份验证，issuer 必须和 Discovery 返回值完全一致 |

1. 注册机密 Web 客户端。以示例域名为例，身份提供方的回调地址为 `https://gateway.example.org/oidc/callback`。当前实现使用 RS256、授权码、S256 PKCE 和 client_secret_post。
2. `team.public_origin` 填写外部 HTTPS 源地址，不带路径或末尾斜杠。将应用 ID 填入 `team.client_id`，通过环境注入 `team.client_secret_env` 引用的密钥。内部 CA 可以用 `team.ca_file` 指定 PEM 根证书，仅对 Gateway 发往身份提供方的请求生效。
3. `team.clients` 预注册的是 MCP 客户端。每个 ID 对应一个回调地址。HTTPS 地址精确匹配。注册 `http://127.0.0.1/callback` 时允许本机原生客户端选择临时端口，地址和路径仍须匹配。使用固定端口的客户端应登记完整 URI。
4. 将每个成员的 issuer 和经验证的 sub 作为角色成员标识。没有任何匹配角色的成员可登录，只能看到空目录。登录后调整角色可立即改变后续请求的权限。身份提供方、应用或客户端信任设置的变化需要重启。
5. 替换示例工单服务地址和工具清单，或改成自己的数据源。工具的服务凭据独立配置，用户身份令牌不会转发给上游。

## 启动与网络边界

```sh
cargo build --locked
./target/debug/gatefinch team.yaml --check
./target/debug/gatefinch team.yaml --team-http 8790
```

校验命令检查结构和环境变量。团队启动时会执行 OIDC Discovery。带 team 的文件无法在 stdio 或演示模式下启动。把 HTTPS 域名的以下路径转发到 `127.0.0.1:8790`，保留对外 Host、Authorization 和 MCP 会话头。关闭流式响应缓冲和自动重试。限制外部请求大小、速率及并发数。请勿记录回调查询参数、Cookie、授权头和令牌请求正文。

| 路径 | 用途 |
| --- | --- |
| `/mcp` | 经过 Gateway 访问凭据认证的 Streamable HTTP 工具入口 |
| `/.well-known/oauth-protected-resource/mcp` 和 `/.well-known/oauth-protected-resource` | 受保护资源与授权服务器发现 |
| `/.well-known/oauth-authorization-server` | 客户端授权端点、令牌端点和支持的授权方式 |
| `/authorize`、`/oidc/callback` | 浏览器授权和身份提供方回调 |
| `/token`、`/revoke` | 授权码兑换、轮换续期和授权撤销 |

## 推荐通过 Sidecar 接入

在客户端的 MCP 配置中填写本地程序路径和团队 HTTPS 入口。

```json
{
  "mcpServers": {
    "gatefinch": {
      "command": "/path/to/gatefinch-sidecar",
      "args": ["--gateway", "https://gateway.example.org/mcp"]
    }
  }
}
```

Gateway 应注册 `gatefinch-sidecar: http://127.0.0.1/callback`。使用私有 CA 时追加 `--ca-file /path/to/root.pem`。仅信任管理员提供的证书。Sidecar 校验发现信息与配置的 HTTPS 源一致，启动本机临时回调端口。调用 `open_login` 打开系统浏览器，在 180 秒内登录，再用 `doctor` 检查可见工具数。账号由浏览器登录结果决定，工具参数不接受主体。再次调用 `open_login` 会先清除本机旧会话并请求撤销旧授权。切换账号时还需在身份提供方选择相应的登录账号。

默认使用 macOS 钥匙串或 Linux Secret Service（需安装 `secret-tool`），仅保存轮换续期凭据及其签发方和主体。访问令牌仅保存在内存中。重启后 `status` 只显示当前进程的状态，`doctor`、搜索或调用会尝试恢复凭据。续期失败或结果不确定时可能需要重新登录。单个进程合并并发续期。同一份持久登录被占用时，其他进程会收到 `profile_in_use`。同时使用多个客户端时可设置不同的 [`--profile` 名称](../../docs/sidecar.md#同时使用两个客户端)。也可用 `--session-only` 在内存中独立登录。此选项也适用于没有系统凭据库的桌面环境。

## 客户端契约

支持下述协议的客户端也可以单独连接 Gateway，无需安装 Sidecar。客户端自行维护凭据、授权状态、业务工具目录和错误恢复。

客户端按 [MCP 授权规范](https://modelcontextprotocol.io/specification/2025-06-18/basic/authorization)发现端点。使用注册的 client_id、redirect_uri、随机 state 和 S256 挑战。授权、兑换和续期请求都要携带 `resource=https://gateway.example.org/mcp`。scope 为 mcp。客户端应验证返回的 state 和授权服务器 iss。

浏览器事务有效 5 分钟，Gateway 一次性授权码有效 60 秒。访问令牌默认 300 秒。每次续期同时替换访问令牌和续期令牌，旧续期令牌再次使用会撤销该次登录。客户端须串行续期并保存新凭据。每次登录最长 8 小时或 2048 次续期，重启会清空所有授权。注销可用 client_id 和 token 向 revoke 端点提交表单。直接向 MCP 发送身份提供方的 ID Token 会被拒绝。

### 登录拒绝与超时

Gateway 只有在找到有效登录事务并核对浏览器 Cookie 后，才向该事务已登记的客户端回调。按 [OAuth 授权错误响应](https://www.rfc-editor.org/rfc/rfc6749.html#section-4.1.2.1) 和[签发方标识](https://www.rfc-editor.org/rfc/rfc9207.html#section-2)返回客户端原始 `state`、Gateway 的 `iss` 和固定错误码。不会转发身份服务的提示、授权码或错误细节。客户端校验回调主机、状态和签发方，且只接受授权码和错误码中的一项。

| 情况 | Sidecar 结果 | 下一步 |
| --- | --- | --- |
| 取消授权、错误组织、身份校验未通过 | `login_denied` | 确认组织与登录账号，主动重新登录 |
| 身份服务报告暂不可用、网络或响应读取失败 | `login_unavailable` | 检查身份服务，稍后重新登录 |
| 未收到有效回调，包括中途关闭浏览器、缺失事务 Cookie | 180 秒后返回 `login_timeout` | 查看浏览器提示，检查回调地址、Cookie 和回环端口 |

建议配套更新 Gateway 和 Sidecar。切换时仍在等待的旧请求会收到 identity_changed。登录进行中发起的新业务请求会收到 login_in_progress，不会排队留给新账号执行。详见[会话行为和验证](../../docs/sidecar.md)。

## 验证范围

```sh
cargo build --locked --workspace --bins --examples
uv run --no-project --with cryptography python tests/team.py
uv run --no-project --with cryptography python tests/team_sidecar.py
```

脚本生成临时根证书、TLS 身份服务和合成用户，使用真实 Gateway 进行协议测试。测试模拟了带 Realm 的提供方以及反向代理保留 Host 的行为。Google 和 Microsoft 的组织声明另有单元测试。Google Workspace、Entra ID 和正式反向代理仍需独立联调。Sidecar 测试使用临时 HTTPS 代理、模拟浏览器和内存凭据，覆盖 40 个并发搜索只续期一次、401 后不重放请求、会话内撤权和切换账号。此脚本不使用系统凭据库。

### 隔离服务实测

```sh
uv run --no-project --with cryptography --with playwright python tests/keycloak_live.py /path/to/keycloak-26.8.4 /path/to/chrome
uv run --no-project --with cryptography python tests/keyring.py
```

第一条需要 JDK 21、全新解压的 Keycloak 和 Chrome 可执行文件。测试只在临时副本导入合成 Realm 和用户。使用临时 CA、回环 HTTPS 代理、无头浏览器及独立浏览器上下文。Sidecar 的系统浏览器启动动作由脚本捕获，交给 Chrome 完成登录。浏览器仅为本次生成的 TLS 公钥设置例外。使用其他 Realm 的登录会被拒绝。可追加 `--sidecar /path/to/gatefinch-sidecar` 选择与测试主机架构匹配的候选程序。第一条命令也会检查 Sidecar 的错误 Realm 回调，要求本机浏览器自动登录与拒绝在 15 秒内完成，之后能主动重新登录。测试确认未签发新凭据，也没有新的上游调用。脚本验证两种接入方式的续期、原会话撤权和越权上游请求数。

第二条仅适用于安装 gnome-keyring、libsecret-tools 和 dbus-run-session 的 Linux 测试环境。使用临时 HOME 和独立会话总线，配合模拟身份提供方验证凭据持久化、轮换和换号。macOS arm64 候选版已在系统钥匙串实测同一流程。下列命令会在当前用户钥匙串创建临时条目，仅使用随机回环端口和合成身份。如果该条目已存在，测试会退出。结束时删除测试条目并复查。

```sh
uv run --no-project --with cryptography python tests/keyring.py --macos-test-item target/aarch64-apple-darwin/release/gatefinch-sidecar
```

[组织登录脚本](../../docs/tenant-test.md)默认使用本机模拟服务。Google Workspace 与 Entra ID 仅完成本地模拟，尚未用真实租户验证。
