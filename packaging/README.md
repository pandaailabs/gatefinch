# Gatefinch v0.01 安装与回退

当前候选版本为 `0.0.1-rc.14`，建议先在隔离环境试用。macOS arm64 提供 Sidecar，Linux amd64 提供 Gateway 和 Sidecar。服务端镜像可以从源码构建。Linux 程序依赖 glibc 和 OpenSSL 3，可用 Debian 12。安装脚本要求 Python 3.10+。macOS 程序未做开发者签名和公证。

## 本机安装

通过可信渠道核对 `SHA256SUMS` 和安装器来源。散列值只能用于校验完整性，同目录清单不提供来源认证。从候选包目录运行命令，将示例散列值替换成清单中对应文件的 64 位十六进制值。

```sh
shasum -a 256 -c SHA256SUMS
python3 install.py gatefinch-sidecar-0.0.1-rc.14-macos-arm64.tar.gz --sha256 "$EXPECTED_SHA256"
"$HOME/.local/gatefinch/gatefinch-sidecar" --version
```

Linux 使用 `gatefinch-sidecar-0.0.1-rc.14-linux-amd64.tar.gz`。桌面登录需要默认浏览器和可用的系统凭据库，Linux 使用 xdg-open 和 secret-tool。只需在进程内保留登录时可以追加 `--session-only`。将安装目录下稳定的绝对路径作为客户端的 command，团队入口参数为 `--gateway https://gateway.example.org/mcp`，由管理员替换域名。登录后检查 doctor 和授权查询。

```sh
python3 install.py --binary gatefinch gatefinch-0.0.1-rc.14-linux-amd64.tar.gz --sha256 "$GATEWAY_SHA256"
"$HOME/.local/gatefinch/gatefinch" team.yaml --check
"$HOME/.local/gatefinch/gatefinch" team.yaml --team-http 8790
```

团队 YAML 和环境变量由管理员单独管理。Gateway 监听回环，需要同机 TLS 反向代理。运行前检查身份提供方、角色、授权服务和配置引用。避免将演示配置用于团队部署。

## 升级和回退

安装时可用 `--prefix` 指定当前用户独占的安装目录。每个组件安装前校验归档、平台和可执行文件的版本。安装后 versions 保留旧目录，稳定链接原子切换。首次安装没有可回退版本。升级前单独备份兼容的配置和凭据引用，避免正在执行写操作时重启服务。

```sh
python3 install.py --rollback
python3 install.py --binary gatefinch --rollback
```

回退使用同一个 prefix。安装和回退都需要重启对应进程。Gateway 重启会清除会话，需重新登录。核验工具目录、授权查询和访客拒绝。超时写请求先人工核验结果。

## 服务镜像

```sh
docker load -i gatefinch-0.0.1-rc.14-linux-amd64-image.tar
docker run --rm --network none gatefinch:0.0.1-rc.14 --version
```

镜像以非 root 用户运行。代理需要和网关共享网络命名空间才能访问回环地址。升级时保留旧镜像 ID 和匹配的配置，回退时恢复两者并验证实际 MCP 调用。此包未包含身份服务、代理或生产凭据。

## 从源码构建

在相应平台的项目根目录执行 `packaging/build.sh`。使用 Rust 1.91，在 Linux 安装 pkg-config 和 libssl-dev。交叉构建时单独准备目标链接器、系统库和 OpenSSL。下载锁定依赖后，安装 cargo-deny 并运行 `python3 packaging/package.py macos-arm64` 或 `python3 packaging/package.py linux-amd64`。产物写入 target/candidates。两套目标文件同时存在时可以省略平台参数。

```sh
docker build --platform linux/amd64 -f packaging/Dockerfile -t gatefinch:0.0.1-rc.14 target/image-context
docker save gatefinch:0.0.1-rc.14 -o target/candidates/gatefinch-0.0.1-rc.14-linux-amd64-image.tar
python3 packaging/package.py
```

最后一步将镜像归档纳入清单。每轮在独立干净的输出目录内构建。候选包包含 Cargo 依赖声明和许可文本，覆盖构建及测试依赖。系统库、基础镜像及第三方权利归属仍需在对外发布前核对。

## 复核第三方声明

打包时保留依赖包内的许可文件相对路径，包括子目录中的第三方声明。依赖缺少主许可时，只接受按包名、版本及许可类型指定的本地副本，清单中以 `local copy` 标记。完整打包后在源码根目录用 Python 3.11+ 运行 `python3 packaging/verify_notices.py`。此步骤需要 Cargo 本地缓存中的原始 `.crate` 包，会核对锁文件散列、归档内符合规则的文件和三个候选包内的声明。镜像另由 `packaging/audit.py` 核验。文件核对不涵盖人工权利审核。

### 核对缺少许可文件的依赖

两个包的主许可文件在源码仓库根目录。下列链接固定到相应 `.crate` 内注明的提交。

- [rmcp 1.8.0](https://github.com/modelcontextprotocol/rust-sdk/blob/25220361d5540715294c501c289d79de4bec2bfc/LICENSE) 使用完整的过渡声明、Apache、MIT 和文档许可说明。
- [keyed_priority_queue 0.4.2](https://github.com/AngelicosPhosphoros/keyed_priority_queue/blob/2656a970a1ff174010bb8ebfb676f922d2d59599/LICENSE.md) 保留上游版权行和原始换行符。

`packaging/license_sources.py` 固定仓库、提交、子目录、文件、Git 对象和 SHA-256。打包和检查均在本地核对文件，检查还会读取锁定归档的原始元数据。依赖升级时应复核新提交上的完整声明。若原始包已带主许可，移除相应的本地副本配置。保留未审核事项，不能仅依据包的 SPDX 标识判定所有源文件的授权。
