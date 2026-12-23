# 需要独立环境的验收

仅使用隔离租户、测试应用和合成工单。记录软件版本、独立样本编号、成功与否、耗时和脱敏错误类型。不要保存登录链接、回调 URL、个人标识、报文、令牌或密钥。失败、超时和中途求助都要记录。

## M1 首次接入

首次开源后收集这两份独立试用记录。使用公开源码时，请从同一个 Git 标签开始，按[源码接入指南](../examples/demo/quickstart.md)操作。下文含镜像的本地试用包由维护者自行构建，未随首个 GitHub 版本分发。

两名未参与开发的使用者分别在已装 Docker Compose 与 MCP 客户端的机器上操作。为两人准备同一份已校验并解压的[本地试用包](#本地试用包)和包内 README，或使用相同的干净源码和[首次接入指南](../examples/demo/quickstart.md)。一轮内保持一致。不预先启动容器或注册客户端。记录所用版本、镜像缓存状态和是否需要下载。首次尝试独立计时，不用复跑替换原记录。

1. 从开始阅读启动说明计时，执行启动、接入客户端、加载演示身份、查 OPS-42。
2. 在客户端从实际响应找到关联构建，再查失败步骤。记录第一条业务响应时间和两步查询结束时间。要求两人各自在 600 秒内得到第一条正确业务响应。
3. 核对返回的构建号、失败步骤和实际值。切换访客，确认可以查工单，构建查询被拒绝。执行清理。

| 样本 | 客户端与平台 | 镜像缓存 | 首次查询秒数 | 两步用时 | 访客拒绝 | 需要帮助或失败原因 |
| --- | --- | --- | --- | --- | --- | --- |
| A | 待测 | | | | | |
| B | 待测 | | | | | |

### 本地试用包

维护者先按[候选包说明](../packaging/README.md)准备本地候选产物。用 Python 3.12 或更新版本从项目根目录执行以下命令。每次构建使用新目录。完成核验后，通过可信渠道提供外层压缩包的 SHA-256，试用者只需看到[包内说明](../packaging/trial.md)。

```sh
python3 -B packaging/trial.py target/review/rebuilt-rc14
(cd target/review/rebuilt-rc14 && shasum -a 256 -c gatefinch-trial-*.tar.gz.sha256)
```

[打包脚本](../packaging/trial.py)先检查候选包，再把演示所需文件、Linux amd64 镜像、许可声明和内部校验清单写到一个归档。解压后执行 `sh demo.sh codex` 或 `sh demo.sh up`。导入镜像前检查文件及同名镜像的 ID。检测到冲突就退出，清理命令只销毁本项目的容器和网络。

维护者在独立的本机 Docker 引擎上复核，需装 Compose 插件和 Codex CLI。下面的命令在可信目录使用本次生成的校验文件。复核其他来源的包时请独立确认摘要。若 Docker 引擎在虚拟机里，给下方测试命令加上 `--temp-root` 和已共享给虚拟机的目录路径。

```sh
archive=target/review/rebuilt-rc14/gatefinch-trial-0.0.1-rc.14.tar.gz
python3 -B tests/onboarding.py --archive "$archive" --trial-sha256 "$(cut -d ' ' -f1 "$archive.sha256")"
```

### 自动化记录

以下均为脚本驱动。表中的 A、B 仍待独立使用者完成。核对人员可在作答后阅读[参考结果](../examples/demo/README.md#查询工单与构建)。

2026-12-23，macOS arm64 上的隔离 Linux 虚拟机使用已加载的 rc.8 amd64 镜像和本地 arm64 Python 镜像。两份新目录分别使用 JSON 和 Codex TOML。[复测数据](experiments/onboarding-rc8.json)从启动命令开始计时，包含目录就绪、连接客户端和工具调用，不包含准备副本、镜像下载与构建、阅读说明、人工编辑和模型推理。

| 客户端 | 目录就绪 | 首次工单响应 | 两步完成 |
| --- | ---: | ---: | ---: |
| stdio 脚本 | 6.44 秒 | 7.49 秒 | 7.55 秒 |
| Codex CLI 0.177.3 app-server | 5.30 秒 | 8.06 秒 | 8.11 秒 |

初次开发验证两种客户端首次查询分别为 5.43 和 6.86 秒。收紧协议检查并排除客户端工作目录的环境文件后得到上表。两次样本不用于估算性能。两份项目同时运行，分别切换角色，关闭一个后另一个仍能查询。停掉构建服务时检查报告离线，工单仍可查询。启动恢复后再次通过目录检查。

同日从 rc.9 源码归档解压到两个新目录并加载本地镜像。[自动化复测](experiments/onboarding-rc9.json)中 stdio 和 Codex 首次工单响应分别为 5.47 秒、7.36 秒，两步完成分别为 5.52 秒、7.42 秒。计时范围与上表一致。

rc.10 用已载入镜像和两个干净的工作区副本[再次计时](experiments/onboarding-rc10.json)。stdio 和 Codex 首次取得工单分别用时 5.95 秒、7.51 秒，两步分别为 6.01 秒、7.56 秒。两个副本均由脚本驱动。

[Codex 临时命令行参数](experiments/onboarding-rc10-cli.json)使用同一个已加载的 rc.10 镜像。脚本检查没有生成 Codex 的 config.toml，两份目录分别在 5.68 秒、6.33 秒收到首条工单，5.74 秒、6.39 秒完成两步。两个服务共用同一副本的 Gateway 网络命名空间，两个项目之间的身份互不影响。运行 `python3 tests/onboarding.py --image --codex-cli` 可复核。用的是 Codex app-server 和固定 MCP 请求，不包含模型推理与真人用时。

### rc.10 试用包与上游重启

对旧版就绪检查补做了一次故障实验。停止构建容器，确认原会话仍能读工单，再启动构建容器。旧脚本只校验可见目录，在重启后 2.38 秒显示 `Ready`。接着手动发起的独立只读请求先返回 `transport`、再返回 `denied`，第 14.46 秒首次观察到正确结果。这些请求均为诊断主动发起，Gateway 没有自动重放。

构建服务重启会丢失旧会话，Gateway 的目录在下一次发现前仍可能保留旧工具名。用临时文件标记新会话的方案在 Docker 20.10 重启后遇到权限错误，已移除。现在两个合成上游在回环地址提供无正文的就绪检查，只有仍有效的会话调用过 `tools/list` 才能通过。启动期间不查询工单或构建。此检查只适用于演示，团队环境的调用失败仍按原有故障规则处理。

[协议测试](../tests/check_quickstart.py)验证初始化后仍未就绪、上个进程的会话无法通过、列目录后就绪、关闭会话后撤销就绪。用已加载的候选镜像和源码工作区运行 `python3 -B tests/onboarding.py --image --codex-cli`，从启动故障服务到原 Codex 会话首次完成两步查询用时 19.21 秒。此计时包含启动和就绪检查。

[最终试用包记录](experiments/trial-rc10.json)来自 macOS arm64 上的全新 Debian 虚拟机，Docker 20.10.24、Compose 5.1.1、QEMU 模拟 amd64。Python arm64 镜像已提前从公共镜像仓库下载。两个副本依次在同一引擎启动。下表从执行启动命令计时，排除下载、解压、阅读、人工操作和模型推理。

| 接入路径 | 镜像状态 | 就绪 | 首次工单 | 两步完成 |
| --- | --- | ---: | ---: | ---: |
| JSON 与 stdio | 首次从包内导入 Gateway | 11.75 秒 | 13.50 秒 | 13.56 秒 |
| Codex CLI 0.177.3 app-server | 已有 Gateway | 12.31 秒 | 14.10 秒 | 14.16 秒 |

用临时命令捕获 `sh demo.sh codex` 的启动参数，再将同一份 MCP 配置传给真实 Codex app-server。没有打开交互界面。切换访客后，原会话能查询工单，直接调用构建被拒绝。关闭第一份副本后第二份仍能工作。恢复构建服务后，第二份的原会话首次即查到工单和构建，含启动共 15.67 秒。退出后隔离引擎中无残留容器。

同名冲突和镜像损坏在真实 Docker 上验证，已有冲突镜像的 ID 未变，损坏的镜像没有导入。远程引擎、引擎出错、缺少校验条目等路径由[模拟测试](../tests/check_trial.py)覆盖。两次独立生成的试用包内容完全相同。外层摘要见试用包记录，内层 11 项文件在 macOS 和 Linux 均通过校验。

### rc.11 复测

[试用包](experiments/trial-rc11.json)在独立的 Debian 虚拟机上按同一流程复测，Python 服务镜像已缓存。首次通过 JSON 配置启动时包含导入 Linux amd64 镜像，工单和两步完成分别用时 6.80、6.85 秒。第二份目录的 Codex app-server 使用已导入镜像，两项用时分别为 7.97、8.02 秒。构建服务重启后，原会话首次两步查询成功，从启动到完成共 8.80 秒。各一次观测，不能直接比较版本性能。两人独立验收仍未完成。

[内置工具目录复核](connector-search.md)覆盖 26 条固定检索。另在 macOS 上两次运行[隔离数据库测试](experiments/connector-live-rc11.json)，每次用检索返回的名字执行 9 个 Redis 和 MySQL 工具，直连交叉回读。每轮 30 次越权写入的审计派发次数均为 0。未使用托管日志或模型。

### rc.12 试用包

[本地试用包计时](experiments/trial-rc12.json)采用两个全新目录，Linux amd64 Gateway 通过 QEMU 执行。导入镜像后，stdio 路径从启动到首次工单响应共 9.485 秒，两步 9.548 秒。第二份用 Codex CLI 0.177.3 的 app-server，分别为 14.459、14.520 秒，重启构建上游到原会话完成查询用时 13.214 秒。两份目录均由脚本驱动，未计入阅读时间和模型推理。独立使用者记录仍为 0/2。

### rc.12 回环与故障验证

在 Linux 验证取消时，进程设置的代理意外接收了回环请求。用[只计数、不转发的本机代理](../tests/loopback_proxy.py)复测，清空 `NO_PROXY` 并在子进程设置 HTTP、HTTPS 和通用代理。[同一脚本在前后两个版本的结果](experiments/proxy-rc12.json)如下。外部对照使用保留域名，代理本地拒绝连接，未请求外部服务。

| 测试目标 | rc.11 到达代理 | rc.12 到达代理 |
| --- | ---: | ---: |
| 本机 HTTP MCP | 2 | 0 |
| 本机日志接口 | 1 | 0 |
| 本机 OIDC 模拟服务 | 1 | 0 |
| 外部 HTTPS 对照 | 1 | 1 |

rc.12 对每个目标 URL 独立判断回环地址。OIDC 的发现、换取令牌和获取签名公钥即使不同源，也按各自的地址选择代理。此策略只检查 URL 中的主机，不会把能解析到回环地址的自定义域名视作 `localhost`。

- [macOS](experiments/cancellation-rc12.json) 与 [Linux amd64](experiments/cancellation-linux-rc12.json) 上，直连和 Sidecar 各收到一次写入、一次匹配的取消请求，审计尝试数都是 1。两端均可在等待取消确认时继续读取同源，另一个上游可用。延迟确认测试在确认到达后也没有重复写入。
- [26 次合成请求](experiments/requests-rc12.json)主动注入参数、权限、工具和超时错误。两次原样重试都失败，两次改参都成功。两次超时分别只派发一次。按身份等权统计和按请求统计分列。另见[用户与服务身份](experiments/identity-rc12.json)。
- [目录失效](experiments/catalog-expiry-rc12.json)覆盖无通知、翻页变更、空结果和恢复。首次与过期后各 40 个并发搜索各用一轮两页，撤权后拒绝触发的刷新用时 0.478 秒，越权派发 0 次。
- 本机临时 Keycloak 26.8.4 和 Chromium 159 的浏览器登录验证通过。两条路径在撤权后都拒绝，目录同步 0.219 秒，4 次被拒请求均无派发。拒绝授权后未产生凭据，新登录成功。[回环身份模拟](experiments/tenant-loopback-rc12.json)和本机签名的 Google、Entra 各 6 例单独统计。两个云租户均待实测。

从根目录构建后运行以下命令。旧版对照在对应的 rc.11 源码归档中使用相同的代理脚本，前三项会失败并返回 1。

```sh
cargo build --workspace --locked
uv run --no-project --with cryptography python -B tests/loopback_proxy.py
python3 -B tests/cancellation.py
python3 -B tests/timeout_recovery.py
python3 -B tests/request_metrics.py
uv run --no-project --with cryptography python -B tests/identity_metrics.py
python3 -B tests/catalog_recovery.py
```

### rc.14 首轮输入的判定

初版将所有客户端的工具定义节省目标统一设为 80%。当直连本来就不在首轮发送定义时，两侧的业务定义占用都是零，节省率无法计算。修订只针对首轮输入，保留首搜前五至少 90%、成功率相对直连最多低 5 个百分点及完整计量要求。总输入、缓存、请求数、调用数、端到端耗时和失败继续公开记录。

| 观察到的客户端行为 | 怎样测量 | 通过条件 |
| --- | --- | --- |
| 首轮内联工具 | 从同一请求移除实验工具，保留其他工具和消息，分别用相同模板计数，核对真实用量 | 各组 200 个与 5 个工具定义的首轮占用相比，Sidecar 至少节省 80% |
| 两边首轮都延迟加载 | 先核对首轮请求，相对于无 MCP 组只有相同数量的命名空间标记，后续目录可发现 200 个与 5 个名称。独立比较真实首轮总输入 | 3 对校准和 60 对同题均不增加，任何一对增加都判失败。定义占用节省率记作不适用 |

[rc.14 延迟加载](experiments/codex-deferred-rc14.json)和[内联加载](experiments/codex-inline-rc14.json)由同一客户端、相同的 Gateway、Sidecar 和合成目录观测。工具清单及程序摘要已核对。固定响应只验证传输结构，没有推理用量。[原记录复算](experiments/codex-criteria-rc14.json)中 rc.9 与 rc.10 均符合新数值目标。旧记录没有同时固定程序摘要，只作历史参考。rc.13 内联工具定义减少 94.53%，首搜未达标，另有 26 项无 CLI 汇总。[rc.14 真实模型三轮对照](codex-rc14.md)已核对相同程序与目录。两组每轮校准各比无 MCP 多 6 个 token，60 对同题首轮全部相同，业务成功各 60/60，首搜 67/75 未达标。

[新脚本](../tests/codex_acceptance.py)保留原判定。用 `--check` 检查所选样本的数值目标。另看 `verified_for_pinned_inputs` 和 `inputs` 确认是否能归属于对应的程序、客户端和目录。单独提交结构观察无法通过。前两条命令应成功，第三条应返回 1。

```sh
python3 -B tests/codex_acceptance.py docs/experiments/codex-rc9-three.jsonl --discovery docs/experiments/codex-discovery-rc9.json --check
python3 -B tests/codex_acceptance.py docs/experiments/codex-rc10.jsonl --discovery docs/experiments/codex-discovery-rc10.json --check
python3 -B tests/codex_acceptance.py docs/experiments/codex-local-rc13.jsonl --check
```

### rc.14 试用与回归

- **当前试用包**　新增按次确认演示调用的说明。连续构建两次，SHA-256 均为 `89c9d401b09549ca1695a8944ac6026fb156a054a07f44a6c6cbfc0d4cbc8151`。与前一包相比仅 README 和校验清单变化。[Codex 与本地模型试用](trial-codex.md)两次完成三问。非交互、未预先授权的对照组在客户端被拦截，未产生网关业务调用。[无模型回归](experiments/trial-onboarding-rc14.json)移除演示镜像后从包内导入，stdio、Codex CLI 分别在 9.319、10.661 秒内完成两步查询。两类自动化验证都不计入新用户计时。
- **前一份试用包**　[许可原文补全后](experiments/trial-origins-rc14.json)连续构建两次，SHA-256 均为 `58cc543b7203160fb5d959fbeb59a5c83b39cf44336a459c3e3d36e5b2e4e40b`。在新建的 Debian arm64 虚拟机中移除预装的 Gateway 镜像，保留示例用 Python 镜像。试用包从本地导入 amd64 镜像，两个隔离目录用真实 stdio 和 Codex CLI 分别在 9.397 和 10.546 秒取得工单，9.443 和 10.596 秒完成两步。切换账号、访客拒绝、停掉构建后继续读工单和恢复后查询通过。自动化脚本使用合成数据，无模型调用，不计入独立新用户。
- 另跑全 amd64 的 Compose 测试时，已载入的 Python arm64 镜像不满足测试的显式平台要求。改用同一镜像索引的 amd64 版本后，两个客户端均通过。[安装与回退](experiments/packaging-origins-rc14.json)在 macOS arm64 和 QEMU 模拟的 Linux amd64 复测。以下记录为早期包，不能与当前校验和混用。

- [补齐依赖声明的试用包](experiments/trial-notices-rc14.json)连续生成两次，SHA-256 均为 `3ded4497e61ea3df149ca0de15f798c4ceafe46e2792f075f07fe64b81c285ce`。使用全新隔离的 Docker 引擎，预载 Python 3.12 示例镜像，移除构建时的 Gateway 镜像后从试用包导入。macOS arm64 客户端连接 QEMU 中的 Linux amd64 Gateway，示例服务用原生 arm64。stdio 和 Codex CLI 分别用 10.012 和 10.510 秒完成工单到构建查询。停掉构建服务后工单仍可查，恢复后 19.501 秒完成两步查询。两个目录隔离、切换账号、访客拒绝均通过。这些是脚本用时。另将三个容器都切为 amd64 重跑 Compose，Sidecar 和 Codex CLI 均通过。

- 使用从 macOS 包中解出的相同 Sidecar 重跑[撤权与目录过期](experiments/catalog-recovery-notices-rc14.json)和[取消场景](experiments/cancellation-notices-rc14.json)。两批 40 路并发搜索各发现两页。撤权和刷新共 0.436 秒，无越权派发。直连、Sidecar 各有一次写入、一次对应取消和一次审计尝试。用本机调试构建重跑[26 次故障混合请求](experiments/requests-notices-rc14.json)，两次修正均成功，两次不变重试均失败，两个超时写请求共派发两次。
- [日志 HTTP 测试](../tests/log_search.py)用回环模拟上游，第一次停机后读到截断的 JSON。原测试重跑 5 次、增加末行观察的两组各 12 次均未再次触发。测试改为持续读取标准错误并等最后一条拒绝请求的审计行完整出现，再停止进程。改后连续 12 次通过。未修改服务端，未证明异常终止时能保留全部异步审计。
- [首次试用包](experiments/trial-rc14-initial.json)第一次解压在虚拟机看不到的目录，工单容器退出。换到共享目录后成功。现在通过 Compose 的 `create_host_path: false` 阻止创建同名目录，保留退出码，输出共享目录提示。在未共享的临时目录复测，Docker 明确拒绝挂载，核对虚拟机内未创建该目录。
- [补齐依赖声明前的试用包](experiments/trial-rc14.json)在同一隔离环境中移除预载的 Gateway 镜像后验证，保留 Python 3.12 示例镜像。原生 macOS 上运行客户端，Linux amd64 服务由 Debian arm64 虚拟机通过 QEMU 执行。仅用合成账号。脚本启动至工单响应分别用时 11.904、14.098 秒，完成两步查询分别为 11.953、14.146 秒。切换访客后构建查询被拒绝，重启上游后原会话恢复两步查询用时 11.938 秒。两个目录相互隔离。两次打包结果逐字节相同。
- [目录过期与撤权](experiments/catalog-expiry-rc14.json)中两个 40 路并发批次均只读两页，目录撤权后的拒绝及刷新耗时 0.369 秒，未授权派发 0 次。[26 次合成请求](experiments/requests-rc14.json)保留拒绝、错误和两次写入超时。两条路径分别派发一次延迟写入，修正参数后 2 次均成功，重复错误参数的 2 次仍失败。[取消测试](experiments/cancellation-rc14.json)每条路径各记录一次写入、一次匹配取消和一次审计尝试。真实数据库的验证版本见下方历史记录。
- [Keycloak 26.8.4 本机浏览器实测](experiments/keycloak-rc14.json)使用临时 Realm 和合成账号。首次用 x86_64 JDK 21，150 秒内未就绪。换用原生 arm64 JDK 21 后通过。两条路径均在续期后的原会话中拒绝已撤销的权限，目录同步用时 0.459 秒。核对了 18 次上游调用，4 次越权被审计且均未派发。两个写入超时各派发一次。异 Realm 登录被拒后未授予凭据，主动重新登录成功。
- [本机回环模拟](experiments/tenant-loopback-rc14.json)独立测得目录同步 0.532 秒。Google Workspace 和 Microsoft Entra ID 各通过 6 项本机签名声明检查，均未登录真实租户。
- macOS arm64 Sidecar 与模拟 Linux amd64 的 Gateway 和 Sidecar 均通过校验拒绝、安装、升级、回退、再升级和四次握手。两次生成的[运行时依赖记录](experiments/runtime-deps-rc14.json)一致。程序检索与候选包内的哈希值一致，详见[检索报告](search-rc14.md)。

### rc.14 目录、身份和连接器复核

使用 macOS arm64、同一调试版 Gateway 和从候选归档解出的 Sidecar。将这两个文件分别放在干净测试副本的 `target/debug/gatefinch` 和 `target/debug/gatefinch-sidecar`，避免修改本机开发程序。两份报告包含程序摘要。

- [9 组本机测试](experiments/routes-rc14.json)使用合成上游、临时身份服务或回环 HTTP。两个 40 路并发批次在首次加载、自然过期时分别请求 2 页，合计 9,112 和 8,918 字节。撤权后原会话被拒，刷新用时 0.325 秒。跨版本分页返回 `catalog_unavailable`，恢复后能重新发现工具，空结果未复用。
- 用户登录和服务身份分开计数。两条路径各有 2 次登录、1 次未登录拒绝和 2 次用户目录翻页。8 次登录后业务请求中，6 次到达上游，2 次访客越权在网关拒绝。上游使用独立服务身份获取 1 页目录，执行 4 次查询与 2 次历史查询。另一次登录恢复测试中，写入后收到 401，40 个请求合并为一次续期，没有重发写入。
- 独立注入故障的 26 次请求按请求统计成功率为 30.77%，按两个身份等权为 38.64%。2 次改参成功，2 次原样重试仍失败。按工具、身份、路径、阶段和超时分组见 `checks.request_metrics`。两条路径各一个写入超时，每条只派发一次。取消测试中两边各一次匹配取消，确认到达前均可读取原上游和另一个上游。
- [临时 MySQL 8.4.13 和 Redis 7.2.4](experiments/connector-live-rc14.json)是本机真实进程。独立运行两次，结果逐字节相同。每次验证 9 个工具、30 次写入拒绝，拒绝请求的上游派发为 0。本地 stdio 另测主键约束、中文参数、前缀限制、TTL、写入开关、撤权与恢复。日志连接器此轮使用模拟 HTTP，早期真实服务联调见[日志说明](logs.md)。

在上述副本根目录执行。命令中的 MySQL 为服务端程序路径，另需 `redis-server` 在 PATH 中。两项数据库脚本会自行启动独立临时实例。

```sh
for test in request_metrics identity_metrics log_search session_recovery cancellation timeout_recovery http_demo sidecar catalog_recovery
do
  uv run --no-project --python 3.12 --with cryptography --with pyyaml python -B "tests/$test.py" || exit 1
done
python3 -B tests/disposable_db.py "$MYSQLD"
uv run --no-project --python 3.12 --with pyyaml python -B tests/connector_live.py "$MYSQLD"
```

### rc.14 三种日志后端同时接入

[两轮记录](experiments/log-stack-rc14.json)来自相互独立的临时目录。Linux amd64 的 Gateway 和 Sidecar 取自候选归档，使用包内镜像的运行库，在 Debian 12.15 arm64 上通过 QEMU 7.2.22 执行。Loki 3.7.11、Elasticsearch 8.17.4 和 OpenSearch Min 2.19.9 均为真实 Linux arm64 程序。只启用回环网络，使用演示身份和合成日志。未调用模型或托管平台。性能数字仅描述此处的隔离环境。

| 每轮结果 | HTTP 直连 | stdio Sidecar |
| --- | ---: | ---: |
| 成功获取服务列表或日志 | 16 | 16 |
| 访客或开发者撤权后拒绝 | 6 | 6 |
| 服务不在白名单，拒绝参数 | 3 | 3 |
| Loki 停机后返回不可用 | 1 | 1 |
| 超时 | 0 | 0 |

每轮 52 次调用均用请求 ID 关联审计并核对主体、工具、阶段和尝试次数。按请求统计的成功率是 61.54%，按开发者和访客等权为 36.36%。测试刻意包含拒绝和故障，访客 8 次调用全部预期拒绝。这两个百分比不能当作正常服务可用率。

- 每个实例前放一个只转发查询的回环 HTTP 计数器。6 次列服务在网关完成。12 次授权拒绝和 6 次无效参数均未触达计数器。26 次实际查询成功，另 2 次在停止 Loki 后各收到一次连接拒绝，计数器向网关返回 502。两条路径均得到 `unavailable` 和 `check_source_health`，无自动重试。
- 观察到网关安装新权限后，直接用已有工具名查询，再检查目录。两轮分别在 0.060 和 0.063 秒内观察到拒绝和目录更新。故意提交无效服务列表后，原来的拒绝继续生效。恢复配置后查询成功。停止 Loki 时另两种后端均可查，修改来源地址后原客户端都能查到新实例独有的日志。
- 三个来源各写入 12 条含中文、双引号和反斜杠的长消息。请求 50 条时，两个入口均返回 4 条，每条裁到 512 个字符，并带缩小查询范围的提示。含文本副本的 MCP 工具结果按紧凑 UTF-8 JSON 计为 13,641 字节，未计传输层封装。另测 2 条限制、降序排列和敏感标记整条遮盖。

准备数据时首次双后端演练遇到 HTTP 400。批量写入触发自动建索引，随后显式建索引冲突。改为先应用字段映射再写入。首次三后端启动前的网络检查读到外层虚拟机的接口列表，未进入用例。改在进程网络命名空间里核对接口后，才开始两轮完整测试。详见[复验步骤](logs.md#同时验证三种后端)和[离线复核](../tests/check_log_stack.py)。

### rc.14 Linux 候选包回归

[12 项回环测试](experiments/routes-linux-rc14.json)使用 Linux amd64 候选归档中的 Gateway 和 Sidecar，以及同版镜像的 6 个运行库。Debian 12.15 arm64 虚拟机用 QEMU 7.2.22 执行 amd64 程序。测试使用隔离身份和合成上游，未调用模型。这里的耗时只用于检查超时和刷新边界。

与 macOS 相同的 9 项测试除耗时外全部匹配。两个 40 路并发批次各取 2 页，撤权后的拒绝和目录刷新耗时 0.231 秒。直连和 Sidecar 各发送一次超时写入。取消测试每条路径均记录一次写入、一次匹配取消、一次审计尝试。

另 3 项检查覆盖组织登录、Sidecar 登录和模拟租户。直连和 Sidecar 续期后均保留原会话。撤权后 0.565 秒完成目录同步，审计中有 4 次拒绝，未向上游派发。另行尝试的 `cloud_claims.py` 需要 Cargo，虚拟机没有安装，启动失败。该源码测试在 macOS 补跑，Google 和 Entra 各通过 6 个本地签名用例。真实租户均待测。

在源码根目录运行 `python3 -B tests/check_linux_routes.py` 可离线比对各报告中的归档、程序、运行库摘要和跨平台结果。若在原生 Linux amd64 复跑，先按[候选包说明](../packaging/README.md)核验可信的候选包校验和，再执行以下命令。需要 Python、PyYAML 和 cryptography。脚本按惯例从 `target/debug` 查找程序，临时目录中放的是候选包里的发行版。

```sh
(
  set -eu
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  cp -R tests examples "$work/"
  mkdir -p "$work/target/debug"
  for name in gatefinch gatefinch-sidecar
  do
    tar -xzf "target/candidates/$name-0.0.1-rc.14-linux-amd64.tar.gz" \
      -C "$work/target/debug" --strip-components=1 "bin/$name"
  done
  cd "$work"
  for test in http_demo sidecar request_metrics cancellation timeout_recovery \
    identity_metrics team team_sidecar session_recovery tenant_login log_search catalog_recovery
  do
    python3 -B "tests/$test.py"
  done
)
```

### rc.13 试用与回归

- [最终试用包](experiments/trial-rc13.json)在独立虚拟机中用合成账号实测。启动至首个工单响应，stdio 用时 14.374 秒，Codex app-server 用时 17.475 秒。两步完成时间分别为 14.421 和 17.500 秒。重启构建服务至原会话两步成功用时 19.581 秒。两次脚本运行不计入首次使用者样本。
- [早先试用包](experiments/trial-rc13-initial.json)在原生 arm64 Python 容器中通过。全 amd64 模拟环境里，两个上游的健康检查先后两次启动失败。手动执行旧检查时服务返回 204，但 Python 启动和请求合计超过 2 秒。改为 Bash 内置 TCP 连接，仍只接受 HTTP 204。原超时、重试次数、镜像和 Gateway 程序保持不变。新试用包增加 [ready.sh](../examples/demo/ready.sh) 并重新校验。
- [健康检查记录](experiments/compose-health-rc13.json)取自同一台双核虚拟机，按运行分别抽取 Docker 轮询可见的记录，按开始时间去重。修改前观察到 41 次 Docker 终止探针的 2 秒超时。修改后连续 3 次运行都完成两步查询、账号切换与访客拒绝。第一、三次完整采样均无 Docker 终止探针，仍各记录到 2 次 Bash 等待状态行超时（退出码 142）。上游未就绪时继续返回非零。第二次运行的观察脚本解析小数秒失败，已排除该次采样。各次观察时长不同，不作吞吐量比较。
- [隔离 Redis 和 MySQL](experiments/connector-live-rc13.json)两轮结果一致，逐次验证 9 个工具的读写和回读。访客、原会话被切换到生产只读、错误配置被拒绝后共 30 次写入均未派发。生产策略仅作用于本地临时库。
- [无通知的目录失效](experiments/catalog-expiry-rc13.json)复核了 61 项目录撤权后剩余 60 项。首次和过期后各 40 个并发搜索均只读两页，分别为 9,112 字节和 8,918 字节。撤权触发的拒绝后刷新耗时 0.455 秒，无越权派发。
- [macOS](experiments/cancellation-rc13.json) 和 [QEMU 模拟的 Linux amd64](experiments/cancellation-linux-rc13.json) 的取消测试均保留每路径一次写入、一次匹配取消和一次审计尝试。另见[按请求的错误分类](experiments/requests-rc13.json)、[身份及服务账号统计](experiments/identity-rc13.json)和[本地模拟组织登录](experiments/tenant-loopback-rc13.json)。
- [macOS](experiments/connector-search-rc13.json) 和 [Linux](experiments/connector-search-linux-rc13.json) 各验证了 26 条固定双语请求和 15 次歧义检索。[历史请求](experiments/search-replay-rc13.json)回放核对 200 对工具、155 次业务调用和 97 组搜索。这里只复核历史数据的一致性。
- [别名热更新](experiments/alias-transfer-rc13.json)在独立的 20 条固定检索中把前五命中从 11 条提高到 18 条，唯一命中从 11 条提高到 13 条。撤销两个工具后 0.451 秒完成目录核对，两个入口均拒绝调用。还原后检索结果与修改前完全一致。这是脚本回归，不计入模型成绩。
- 使用 Codex CLI 0.177.3 对相同的真实 MCP 程序发送两组固定响应。原云模型标签[首轮延后加载](experiments/codex-discovery-rc13.json)。本地模型标签[首轮携带完整工具定义](experiments/codex-inline-local-rc13.json)。这两项测试都不涉及模型推理。[独立推理实验](codex-local.md)另行保留了逐轮用量、失败和检索记录。
- [回环代理复测](experiments/proxy-rc13.json)的三组本机请求均未经过代理。隔离的外部域名对照命中代理一次，代理拒绝连接，未访问外部服务。

### M1 分页与通知丢失

运行 `python3 tests/catalog_recovery.py`，需等待一次真实的 60 秒缓存过期。测试使用本机 Gateway 和两个独立 Sidecar，回环代理对 GET 返回 405，POST 仍由 Gateway 处理。直接客户端单独确认授权已生效。代理逐页核对请求，Sidecar 的字节数为目录响应的 JSON 序列化大小。

[rc.10 实测](experiments/catalog-expiry-rc10.json)首次发现 61 个工具，撤权后剩余 60 个。每次 40 个并发搜索只发出两次 `tools/list`，每页最多 50 项。两次合计分别为 9,112 和 8,918 字节。旧目录仍列出工具时直接调用已被拒绝，越权派发为 0。第一个 Sidecar 收到拒绝后再次搜索立即刷新，第二个不做调用，60 秒后才再次搜索。后者验证按需刷新，未测量后台推送时间。

翻页中途变更授权后，旧游标失效，Sidecar 返回 `catalog_unavailable`，未交付混合目录。下一次搜索获得当前唯一可见的工具。空目录也没有被缓存，恢复授权后再次搜索立即可见。

[rc.11 复测](experiments/catalog-expiry-rc11.json)使用 macOS 候选 Sidecar。首次及过期后各执行 40 个并发搜索，各触发一轮两页的目录请求。无通知情况下，从更新配置到拒绝后再次搜索看到新目录用时 0.443 秒，未授权派发为 0。此处为一次本地观测。

### M1 取消与超时

```sh
cargo build --workspace --locked
python3 tests/timeout_recovery.py
python3 tests/cancellation.py
```

超时测试先记录写入再延迟确认。取消测试将并发限制设为 1，同时暂缓写入与取消通知的响应。先从另一会话取消相同编号，再从原会话取消不存在的编号。两次都应无效。原调用仍占用名额时，另一上游可以查询。原会话正式取消后，核对上游收到的会话、请求编号、通知数、实际写入数与 Gateway 审计。接着用原会话再次读取同一来源，要求在上游发回两种确认之前成功。重复发送旧取消通知不得影响下一次读取。

[三轮实测记录](experiments/cancellation-rc9.json)使用 macOS 上的 Gateway、候选版 Sidecar 和合成 HTTP 服务。六次写入各收到一条匹配通知，均只执行一次。取消到下一次读取完成约 108 至 123 毫秒，包含测试轮询审计与通知的等待时间。此项只证明单次派发和恢复能力，不推断远端事务状态。

rc.10 在 [macOS](experiments/cancellation-rc10.json) 与 [Linux amd64 用户态模拟环境](experiments/cancellation-linux-rc10.json)各跑一次直连和 Sidecar。四次取消均只写入一次，后续同来源读取均在写入响应和取消确认之前完成。

## M2 组织登录

可用[组织登录验收脚本](tenant-test.md)执行本机模拟或在受控环境进行交互式联调。每次只测试一个提供方。按[团队配置](../examples/team/README.md)准备独立 HTTPS 入口、合成开发者、无授权访客和只包含测试记录的上游。确保上游能单独统计 tools/call。直连和 Sidecar 分别走一次下表。撤权前后保持同一 MCP 会话。另记等待续期和目录同步耗时。

| 操作 | 通过条件 |
| --- | --- |
| 未登录 | 直连 initialize 返回 401。Sidecar 的 doctor 提示登录，无上游调用 |
| 开发者授权和续期 | 首次列目录和查询成功。等待访问凭据过期，续期一次，原会话仍能查询 |
| 移除角色的工具授权 | 确认配置已生效，原会话直接猜工具名被拒。60 秒内目录移除。用请求 ID 核对拒绝审计 |
| 恢复授权并切换访客 | 原授权目录不再可见。访客调用被拒。拒绝和未登录请求共到达上游 0 次 |
| 错误组织 | 提供方或 Gateway 拒绝。区分两处拒绝，记录是否实际进入 Gateway 的组织校验 |
| 上游故障 | 停止一个隔离上游，另一上游仍能查询，无重复写入 |

Google Workspace 覆盖个人账号、缺失 hd 和另一个组织域。Entra ID 覆盖其他租户。Keycloak 覆盖同一服务器的另一个 Realm。如果提供方已拦截错误租户，保留这条结果，另用签名测试和声明单元测试覆盖 Gateway 的拒绝逻辑。禁止放宽真实组织策略来制造测试条件。

| 提供方 | 直连 | Sidecar | 证据范围 |
| --- | --- | --- | --- |
| Google Workspace | 待测 | 待测 | [本机签名测试](../tests/cloud_claims.py)覆盖 hd、缺失域、其他域、错误签发方和受众。缺独立租户 |
| Microsoft Entra ID | 待测 | 待测 | [本机签名测试](../tests/cloud_claims.py)覆盖 tid、其他租户、错误签发方和受众。缺独立租户 |
| Keycloak | 本机实测 | 本机实测 | [浏览器测试](../tests/keycloak_live.py)覆盖[撤权、超时、停服隔离和上游替换](../tests/team_routes.py) |

### rc.14 登录拒绝复核

[Linux 发行版模拟组织登录](experiments/organization-loopback-rc14.json)在独立网络命名空间中分别跑了两轮。每种规则每轮收到 14 次授权请求。两条入口共完成 4 次成员或访客登录，8 次签发后被 Gateway 拒绝，另 2 次由提供方直接拒绝。每轮 4 次工具越权都在授权阶段被拒，2 次超时写入各派发一次。四次目录同步耗时 0.140 至 0.469 秒。联网环境直接启动模拟程序时在初始化阶段被拒。复跑方法见[隔离 Linux 演练](tenant-test.md#在隔离-linux-环境模拟两种组织登录)。

修改共用测试代码后，在 macOS 复跑了本机 Keycloak 和 Chromium 以及原本的回环和签名测试。Keycloak 目录同步耗时 0.345 秒，错误 Realm 拒绝后可明确发起新登录。该轮证据保存在同一报告的 `macos_arm64` 下。Google 和 Entra 真实租户仍待验证。

[本机模拟身份服务](experiments/tenant-rejections-rc14.json)分别验证了提供方拒绝、兑换授权码后因签发方不匹配被网关拒绝。直连和 Sidecar 在原会话续期，撤权后目录同步耗时 0.116 秒，4 次授权拒绝均有审计，越权派发 0 次。两个超时写请求各只派发一次。Google 和 Entra 各 6 项本机签名用例也通过。真实隔离租户仍待验证。

[Keycloak 浏览器复测](experiments/keycloak-recheck-rc14.json)使用临时 Realm、合成账号和独立 Chromium 上下文，两条入口撤权后都拒绝调用。目录同步耗时 0.535 秒。错误 Realm 测试未签发 Gateway 凭据，之后重新登录成功。

[报告回归测试](../tests/check_tenant_evidence.py)覆盖账号选择不确定、取消、超时、异常脱敏、禁止覆盖旧报告和模拟结果区分。使用不存在的测试目录复现启动失败，原脚本只返回非零退出码，新脚本额外留下启动阶段未完成记录。未使用真实租户或组织账号。

## 本地身份和服务调用计数

用 [identity_metrics.py](../tests/identity_metrics.py) 让临时签名服务签发两个身份，分别从 HTTP 和 Sidecar 调用。测试上游只接受独立的临时服务凭据。统计用户登录、目录、业务和按身份等权的结果，再对照服务凭据对应的上游请求数。另跑故障脚本保留超时和拒绝事件。

```sh
cargo build --workspace --locked
uv run --no-project --with cryptography python tests/identity_metrics.py
python3 tests/request_metrics.py
```

对应 rc.10 的[本地身份计数](experiments/identity-rc10.json)和[合成故障记录](experiments/requests-rc10.json)。存储测试另见[多进程配置](sidecar.md#同时使用两个客户端)。

rc.11 本机调试构建的[模拟身份测试](experiments/identity-rc11.json)共发起 8 次登录后业务调用。6 次授权调用到达模拟上游，2 次访客越权在网关被拒。另有两条路径各一次未登录拒绝。[故障测试](experiments/requests-rc11.json)核对 26 个请求与审计记录，含 2 次预期超时。两次修正参数均成功，两次原样重试仍失败。以上均未接入云端租户。

## M3 真实客户端对比

[rc.14 本地 Sidecar 与 FastMCP BM25](codex-local-search.md)各做一轮 20 题，使用相同的 Qwen3.5-4B 和中立说明。首搜分别命中 14/25 和 4/25，答对 13/20 和 4/20。另做固定搜索词、开启与关闭别名的交叉回放。

[rc.14 双查询实验](codex-pair-schema.md)只测试本地 Sidecar。正式三轮的 75 步中有 54 步在首次业务尝试前见过目标，其中包含提前搜索和重复搜索。正式首搜仍为 43/75。额外的单轮实验在同一工作区交替运行两份 Sidecar，单独校验每题首轮消息、其他工具定义和计量，不并入正式成绩。

[rc.14 本地 Codex 与 Qwen3.5-4B](codex-local-vocabulary.md)内联工具定义从 14,400 降到 788 token。直连答对 38/60，Sidecar 答对 40/60，总输入少 71.65%，未缓存输入多 25.65%。首搜命中 43/75，未通过。[验收脚本输出](experiments/codex-local-vocabulary-acceptance-rc14.json)分别列出计量、首搜及成功率。

[rc.14 新题和操作别名](codex-vocabulary.md)单独完成 120 个业务任务和 9 次校准。两侧业务成功 60/60，Sidecar 首搜 75/75，前五目标全部为第 1 项。首轮输入 60 对相同。[当前判定](experiments/codex-vocabulary-acceptance-rc14.json)通过。运行下方命令应返回 0。新组会额外验证下发别名和新题摘要，不能混用旧的结构观察。

```sh
python3 -B tests/codex_acceptance.py docs/experiments/codex-vocabulary-rc14.jsonl --discovery docs/experiments/codex-vocabulary-deferred-rc14.json --check
```

[rc.14 三轮报告与复核命令](codex-rc14.md)覆盖同题的 120 个真实业务任务及 9 个校准会话。所有计量均可核对。原判定未通过首轮降幅和首搜，按实际加载方式分组后仅首搜未通过。下列命令复核原别名旧题，预期返回 1。

```sh
python3 -B tests/codex_acceptance.py docs/experiments/codex-rc14.jsonl --discovery docs/experiments/codex-deferred-rc14.json --check
```

[rc.11 Rust 短说明版对直连](codex-native.md)完成 60 对业务任务和 9 个校准会话。短说明版 59/60，首搜 63/75，总输入比直连多 4.63%。运行 `python3 -B tests/codex_paired_report.py docs/experiments/codex-rc11-native.jsonl --fresh --check` 时，首搜与初始输入两项未通过，返回 1。[别名回放](experiments/codex-native-aliases-rc11.json)只用于分析已知失分原因。

[rc.11 初始化说明实验](codex-intro.md)用同一版 Sidecar 分别运行默认流程和附带服务说明的流程。每条路径各完成 20/20。总输入下降 27.32%，未缓存输入增加 13.01%。这组对照没有直连组，首轮输入每题增加 58 个 token。实验适配器只用于隔离测试。

[rc.10 新题实测](codex-fresh.md)用同一批工具测试了 20 道不同表述的任务。运行 `python3 tests/codex_paired_report.py docs/experiments/codex-rc10.jsonl --fresh --check` 可以复核首搜、成功率和首次输入。旧题的[首搜回放](experiments/search-regression-rc10.json)只检查排序，单独报告。

[rc.9 三路实测](codex-three-way.md)与[rc.7 直连对照](codex-paired.md)保留独立的调用记录、无工具校准和评分入口。运行 `python3 tests/codex_paired_report.py docs/experiments/codex-rc9-three.jsonl --three-way --check` 时，任何目标未达到或计量不完整都会返回非零。去掉 `--check` 可只查看报告。已归档结果可以离线复算。

[合并只读步骤实验](codex-reads.md)将程序复制到独立目录后运行，所有业务任务及校准共用一套固定构建。该实验的输入节省和成功率差距均未通过。检查历史结果时，应在对应版本的源码归档中校验当时的源文件清单。

另可独立运行[首轮目录检查](codex-paired.md#本机首轮目录检查)。固定响应由本机服务提供，该检查不使用模型额度，不能代替真实任务成功率和输入 token 验收。

[检查候选组](codex-inspect.md)补充了从首轮到后续请求的输入统计。首搜 53/75，执行前目标曾出现在候选中 75/75，后者仅用于诊断。原首搜和输入验收均未通过。一次参数错误无法按原输入回放，单独保留。对照三种流程可运行 `python3 -B tests/codex_read_study.py docs/experiments/codex-rc10.jsonl docs/experiments/codex-rc10-reads.jsonl docs/experiments/codex-rc10-inspect.jsonl`。

## M3 候选检查

运行 [构建与安装](../packaging/README.md) 后，两平台分别运行 `python3 tests/install.py target/candidates`。要验证两个不同版本，运行 `python3 tests/install.py target/candidates --previous target/candidates-rc13`，其中前一版归档和清单保存在独立目录。脚本逐次验证二进制、版本、initialize 和 tools/list，依次运行旧版、升级、回退和再升级。省略 --previous 时只验证同版本不同归档的切换。

在保留两个平台 release 文件和完整候选目录的构建机上，使用 Python 3.11+ 和 Gitleaks 运行下列命令。

```sh
cargo deny --locked --offline check licenses
python3 packaging/verify_notices.py
python3 packaging/audit.py --bundle
python3 tests/compose_demo.py --codex --image gatefinch:0.0.1-rc.14
```

可选的 `--bundle` 在扫描通过后将同一份源码和单独的校验文件写入 `target/review/`。也可用 `--bundle target/review/reads` 将本轮交付单独归档，保留同一构建早先的记录。两名试用者分别解压到新目录，按 `examples/demo/quickstart.md` 操作。归档不含编译结果、镜像或本机运行数据。

构建机需已缓存两个平台的 Cargo 锁定依赖。脚本按目标重建第三方声明并与归档逐字节比较，读取候选镜像中 Debian 的安装清单，记录包名、版本、架构、版权文件路径和 SHA-256 到 target/audit/debian.json。仅检查当前 Debian 镜像布局，不判断法律义务。

检查脚本要求归档内容、目标架构、构建出的可执行文件、清单与镜像层一致。敏感信息扫描覆盖脚本列出的源码目录和候选归档中可解析内容。Debian alternatives 下的链接和纯文本记录可能采用 .gz 后缀。遇到当前 Gitleaks 的解压错误时，检查脚本从镜像层读取链接目标字符串和文本，另存临时文本再扫描，不跟随链接。其他扫描错误会使检查失败。若新增源码顶层目录，需更新检查范围。扫描结果不覆盖 Git 历史、任意二进制载荷、第三方代码权利或商标。正式公开前单独复核。

### rc.14 依赖声明补全

**当前包已核对上游原文。** [锁定源码记录](experiments/notices-origins-rc14.json)来自 Cargo 原始归档。按记录中的提交读取公开仓库的目录树和许可文件。[rmcp 1.8.0 的 LICENSE](https://github.com/modelcontextprotocol/rust-sdk/blob/25220361d5540715294c501c289d79de4bec2bfc/LICENSE)含许可过渡说明、Apache 2.0、MIT 文字和文档许可说明。此前只使用项目根目录的 Apache 文本，遗漏了上游特有内容。现保存 12,227 字节的完整原文。[keyed_priority_queue 0.4.2 的 LICENSE.md](https://github.com/AngelicosPhosphoros/keyed_priority_queue/blob/2656a970a1ff174010bb8ebfb676f922d2d59599/LICENSE.md)与本地 1,081 字节副本一致。两份声明都按原始换行符写入。

[来源校验](../packaging/license_sources.py)核对 SHA-256 和 Git 文件对象。离线检查还要求锁定包内的仓库、版本、提交、子目录与许可标识吻合。三个旧包均被新检查拒绝，[新包](experiments/packaging-origins-rc14.json)仅 `INSTALL.md` 与 `THIRD-PARTY.txt` 变化。三个二进制逐字节相同，[系统依赖报告](experiments/runtime-deps-origins-rc14.json)仅镜像 ID 变化。镜像复用上一包经校验的两层基础文件系统，后续步骤使用项目 Dockerfile。本地原文核对不覆盖其他源文件的独立声明或全部分发权利。

**此前的本地检查**

此前打包和检查共用同一个仅扫描顶层文件的函数，旧包能通过自检。新增[独立归档复核](../packaging/verify_notices.py)，按目标读取 Cargo 元数据，根据包名、版本和来源在锁文件中定位 SHA-256。从本机缓存的原始 `.crate` 中直接读取条目，核对解包内容及成品的 `THIRD-PARTY.txt`。完整候选审核会自动运行这项检查，单独运行可输出[本次清单](experiments/notices-rc14.json)。

- 新检查拒绝旧 macOS 包。修复后 macOS 182 个依赖、Linux 189 个依赖，去重 193 个原始归档全部匹配。按归档路径去重，新收录 6 个嵌套许可文件和 10 个顶层文件，后者包括 `UNLICENSE`、`COPYRIGHT`、`THIRD_PARTY`。按文件路径计数，同文可能多次出现。
- 三个可执行归档相对上一版仅 `INSTALL.md` 和 `THIRD-PARTY.txt` 改变。两平台的 Sidecar 和 Linux Gateway 均验证了错误校验和拒绝、从 rc.13 升级、回退和再次升级，每个程序做了四次 MCP 握手。Linux 使用 amd64 Python 和 QEMU。镜像 ID 变化，[系统库复核](experiments/runtime-deps-notices-rc14.json)的其余内容与[前次](experiments/runtime-deps-rc14.json)一致。未对外发布，沿用 rc.14，试用请核对上文的新散列值并使用独立环境。
- `rmcp 1.8.0` 和 `keyed_priority_queue 0.4.2` 依赖包未附主许可，使用两份明确标记的本地副本。文件名匹配无法识别每个源文件内的署名条款，副本来源、版权、分发权、名称和基础镜像仍需人工复核。

维护者可以从[两份许可副本的来源记录](experiments/notice-origins-rc14.json)开始复核。本机按 `Cargo.lock` 的 SHA-256 校验两个原始包，再从各自的 `Cargo.toml` 和 `.cargo_vcs_info.json` 读取仓库、许可标识、提交及子目录。两份本地文本与候选包清单匹配。按包内记录，待核对的源仓库版本是 [rust-sdk 的 2522036](https://github.com/modelcontextprotocol/rust-sdk/tree/25220361d5540715294c501c289d79de4bec2bfc) 与 [keyed_priority_queue 的 2656a97](https://github.com/AngelicosPhosphoros/keyed_priority_queue/tree/2656a970a1ff174010bb8ebfb676f922d2d59599)。当时未读取这两个远端提交的许可原文。上方的最新检查已补验原文。

### rc.11 系统库检查

rc.12 重跑同一检查，[依赖清单](experiments/runtime-deps-rc12.json)两次逐字节一致。[rc.13 清单](experiments/runtime-deps-rc13.json)保留供查阅。下面的命令使用 [rc.14 候选产物](experiments/runtime-deps-rc14.json)。复核旧实验的源码清单时，在各自版本的源码归档中执行校验。

[静态检查脚本](../packaging/runtime_deps.py)先校验上述候选文件，再用支持 ELF 和 Mach-O 的 LLVM objdump 读取二进制元数据。在本机构建机上两次生成的[依赖清单](experiments/runtime-deps-rc11.json)逐字节一致。只有相同构建可直接用 `cmp` 比对。若 LLVM 工具命名为 `llvm-objdump`，给脚本传入 `--objdump llvm-objdump`。

```sh
python3 -B tests/check_runtime_deps.py
python3 -B packaging/runtime_deps.py > target/runtime-deps.json
cmp docs/experiments/runtime-deps-rc14.json target/runtime-deps.json
```

- Linux amd64 的 Gateway 和 Sidecar 直接引用的版本名包括 `GLIBC_2.34`、`OPENSSL_3.0.0` 和 `GCC_4.2.0`。在候选镜像中沿依赖递归检查了 6 个动态库文件（含加载器）、各自的 SONAME 和引用的版本名。由 `libc6`、`libssl3` 和 `libgcc-s1` 提供，归属与版权文件摘要均可核对。脱离镜像安装时，仍需在目标系统验证这些依赖。
- macOS arm64 Sidecar 的加载器是 `/usr/lib/dyld`。4 条动态库路径指向系统提供的 CoreFoundation、Security、libSystem 和 libiconv。11.0 是 Mach-O 记录的构建目标，未在 macOS 11 上实测。

此项覆盖当前候选的静态依赖及版本名。它不验证运行时按需加载的插件、每个导出符号、其他镜像布局或第三方授权范围。安装、启动和 MCP 握手仍按前面的步骤单独验证。
