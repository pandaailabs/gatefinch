# 组织登录验收

在同一台隔离的 macOS 或 Linux 机器上运行真实 Gateway、Sidecar 和两个合成上游。脚本先通过 HTTP 客户端和 Sidecar 分别验证未登录拒绝、成员登录、续期，再在原会话撤权，切换访客，最后尝试不符合组织要求的测试账号。无需改动已部署的服务或配置。

## 无租户时在本机演练

在项目根目录准备 Rust、Python 3.11 或更新版本和 uv，执行下列命令。

```sh
cargo build --workspace --locked
uv run --no-project --with cryptography python tests/cloud_claims.py
uv run --no-project --with cryptography python tests/tenant_login.py --output target/rehearsal.json
```

第一项 Python 测试在本机签发 ID Token，分别按 Google 和 Entra 的组织规则校验。第二项使用本机模拟的身份提供方、临时 CA 和浏览器替身，运行完整的回环流程。[rc.14 演练记录](experiments/tenant-loopback-rc14.json)中的 `loopback_simulation` 只证明这套流程在本机跑通。它不包含云端登录。输出路径必须是新文件。

[补充演练](experiments/tenant-rejections-rc14.json)使用本机模拟的签发方，真实 Gateway 和候选包内的 Sidecar。两条入口各验证两类拒绝。提供方直接拒绝时没有签发令牌。另一次提供方返回授权码，随后签发使用其他 Realm 地址的 ID Token，Gateway 拒绝登录。测试检查每次签发计数及授权结果，未向云端发送请求。

## 在隔离 Linux 环境模拟两种组织登录

[两轮记录](experiments/organization-loopback-rc14.json)来自 Debian 12.15 虚拟机。用 QEMU 运行 [Linux amd64 候选程序](acceptance.md#rc14-linux-候选包回归)，原样使用 Gateway 内置的 Google 和 Entra 签发方规则。网络内只有回环接口。Discovery 使用固定的签发方名称，授权、令牌交换和取公钥走临时的 localhost 服务。测试使用临时 CA、合成账号和浏览器替身。没有接入云端账号、真实租户或第三方登录页面。

原生 Linux 上使用干净的测试目录，按上节准备构建或把两个已核验的候选程序解到 `target/debug`。需要 Python 3.11 以上、cryptography、iproute2、util-linux 和可用的非特权用户命名空间。在项目根目录执行，输出路径需为新文件。

```sh
python3 -B tests/organization_checks.py
sh tests/organization_loopback.sh google --output target/google-loopback.json
sh tests/organization_loopback.sh entra --output target/entra-loopback.json
```

[启动脚本](../tests/organization_loopback.sh)创建一次性的用户、网络和挂载命名空间。仅在其中为两个签发方配置回环解析。测试程序遇到其他网络接口、代理或非回环解析会退出。系统禁止用户命名空间时，请换用支持它的隔离 Linux 虚拟机。无需修改宿主机的 hosts 文件或信任设置。

两种入口都执行成员登录、续期、原会话撤权、上游故障、切换访客及拒绝用例。组织校验失败时，[模拟服务](../tests/organization_loopback.py)仍在签名中保留有权限成员的主体标识。Google 缺失 `hd` 的个人账号含已验证的同域邮箱，另测其他域。Entra 分别缺失 `tid` 和使用其他租户。两组还覆盖错误签发方、错误受众以及提供方拒绝。每次拒绝都检查是否产生新的客户端授权或 MCP 请求。

输出的 `measurement` 固定为 `loopback_simulation`，`provider` 为 `loopback`，`simulated_provider` 标记测试的规则。该脚本不接受真实租户配置。下节的 Keycloak 使用本机真实服务。Google 与 Entra 的云端验收仍需单独进行。

## 本机 Keycloak 浏览器验证

[rc.14 记录](experiments/keycloak-rc14.json)使用 Keycloak 26.8.4、原生架构的 JDK 21 和 Chromium 159。准备未配置的 Keycloak 发行目录和 Chrome 可执行文件。让 `JAVA_HOME` 和 `PATH` 指向同一 JDK。在已构建 Gateway 的项目根目录执行以下命令，三个变量分别为发行目录、浏览器程序和解包后的 Sidecar 程序路径。

```sh
uv run --no-project --python 3.12 --with cryptography --with playwright \
  python -B tests/keycloak_live.py "$KEYCLOAK_HOME" "$CHROME" --sidecar "$SIDECAR"
```

脚本复制服务到临时目录，使用两个独立 Realm、临时证书和合成账号跑浏览器登录。它会检查续期、原会话撤权、切换账号、错误 Realm 拒绝以及登录恢复。若输出就绪信息前超过 150 秒，先检查 JDK 架构和 Keycloak 启动情况。首次使用 x86_64 JDK 的失败也保留在记录中。

## 使用真实隔离租户

仅在有授权的测试应用、合成账号和隔离浏览器环境中运行。每次只选一个租户。程序会在本机创建临时权限文件和服务，浏览器与 Gateway 需能访问所选身份提供方。没有可信任的 localhost 证书或应用不接受此类回调时，改按[人工验收流程](acceptance.md#m2-组织登录)使用已注册的隔离 HTTPS 入口。

1. 按[团队登录配置](../examples/team/README.md)准备测试应用。将 Web 应用回调登记为 `https://localhost:18443/oidc/callback`。若选用其他本机端口，请同步修改下方的端口。脚本在 IPv4 回环地址提供 HTTPS，浏览器需能解析并信任该地址。直接接入和 Sidecar 的原生客户端回调各用一个独立的临时端口。
2. 在项目外创建私有目录，放置供 localhost 使用的证书链 `server.pem`、仅限测试的对应私钥 `key.pem`、信任根 `ca.pem` 以及 `settings.json`。保护好私钥和配置。此 CA 只用于连接本机代理。Gateway 访问云端提供方时使用系统信任设置。
3. 在下方模板中填入测试应用标识和同一组织中两个账号在该应用的不同 `sub`。成员获得工单与构建权限，访客没有工具权限。另备组织以外的测试账号。Google 还需一个无托管域的个人测试账号。不要把应用密钥放入文件、命令行或测试报告。

Google Workspace 的配置格式如下。

```json
{
  "provider": "google",
  "hosted_domain": "example.org",
  "client_id": "test-application",
  "port": 18443,
  "member": "member-subject",
  "guest": "guest-subject"
}
```

Microsoft Entra ID 将 `provider` 改成 `entra`，将 `hosted_domain` 一项替换为 `tenant_id`，值为测试租户的小写标准 UUID。脚本使用对应提供方的固定签发方规则。

在交互式终端执行下列命令。按提示输入本次测试的应用密钥，终端不回显。可用 `--sidecar` 指定本机候选程序。

```sh
uv run --no-project --with cryptography python tests/tenant_login.py \
  --isolated-tenant /path/to/private-test-registration \
  --output target/tenant-first-attempt.json
```

每次等待当前提示再在浏览器中选择指定账号。测试其他组织或个人账号时，每次拒绝后脚本会询问是否确实选择了该类账号并看到拒绝。只有确认无误时才输入 `y`。若取消登录、选错账号或无法辨别，按回车保留未完成记录。程序用临时会话，不写系统钥匙串。浏览器可能保留登录状态，结束后清理测试浏览器配置。请勿在多人共用的日常浏览器运行。

## 怎样判读结果

- `measurement` 标出运行方式。`interactive_tenant` 仅说明选择了交互式测试。先检查 `status` 是否为 `completed`，再按入口核对 `operator_confirmed_selection` 和 `rejected_login_callback`。前者来自测试者本人，不能独立证明身份提供方拒绝的原因。
- 传入 `--output` 后，脚本会在启动前以仅本人可读写的权限独占创建文件。正常退出前写入报告。输入不完整、等待超时、检查失败或按 Ctrl+C 时，脚本以非零状态退出，记录 `incomplete`、`stage`、`failure` 和已经观察到的回调。报告不写入异常原文。若进程被强制终止或磁盘不可写，文件可能为空或缺失，同样按未完成处理。
- `expiry_wait_seconds` 记录主动等待访问凭据过期的时间。`refresh_and_query_seconds` 分别记录两条路径续期和查询的合计用时，直连还包含确认旧凭据已失效的请求。
- 两条路径均须在访问凭据过期后续期并继续原会话。撤权后要求目录在 60 秒内更新。核对 4 条拒绝的审计记录及 0 次越权派发，2 次写入超时各只派发一次。停止构建上游期间工单查询应继续成功，替换后两步查询应恢复。
- `rejected_login_callback` 中 `provider_error` 表示提供方返回错误。值为 `code` 表示 Gateway 收到授权码后拒绝了登录，仍要结合签名测试判断组织校验。如果提供方在回调前拦截、网络故障或浏览器超时，脚本以未完成退出。单独记录发生的阶段，不能把这些情况计作 Gateway 的组织拒绝。
- 只将提供方、测试编号、阶段、耗时、计数和结论填入[验收记录](acceptance.md)。首次失败单独保留，不能以成功复跑覆盖。不要上传账号标识、登录链接、密钥、浏览器截图或回调报文。
