# PodVM Lab

Run two real containers on port 8080 inside one unprivileged Linux container. A disposable QEMU guest runs Docker. The optional integration test uses the upstream OpenSandbox server, execd and Python SDK.

在一个普通 Linux 容器里验证多个 Sandbox。每个实例运行原有镜像，拥有自己的网络命名空间、进程和文件系统。可构建 Linux AMD64 和 ARM64 镜像，适合可信的集成测试。

**试验版本，建议先在 AMD64 上跑。** 本地 ARM64 Docker Desktop 已通过基础自检和 OpenSandbox 示例。GitHub 托管的 ARM64 环境曾多次出现访客 Docker 启动实例超时，详见 [验证记录和限制](docs/troubleshooting.md)。不要据此承诺部署环境的延迟或可用性。

```text
Pod / non-root runner
  ├── 127.0.0.1:18081 ───┐
  ├── 127.0.0.1:18082 ───┤       one QEMU guest, software emulation
  │                       ├───── Docker bridge ── A  0.0.0.0:8080
  │                       └───────────────────── B  0.0.0.0:8080
  └── 127.0.0.1:19090 ◀───────── callbacks via 10.0.2.2:19090
```

外层运行时以 UID 65534 启动，去掉全部 Linux capabilities，根文件系统只读。无需特权 Pod、宿主机 Docker socket、KVM、TUN、嵌套 user namespace 或 Kubernetes API 权限。需要可写临时目录和允许 QEMU TCG 动态生成代码的运行环境。

## 快速验证

在有 Docker、BuildKit 和 Bash 的开发机执行。构建需要访问 Docker Hub 与 Alpine 软件仓库。首次下载时间取决于网络。使用近期 Docker，按平台导入镜像需要 Engine API 1.48 或更高版本。

```bash
git clone https://github.com/littlecrabzzz-alt/podvm-lab.git
cd podvm-lab
./lab build
./lab doctor
./lab smoke
```

Windows 使用 WSL2 的 Linux shell。只想在仿真 Pod 里跑时，到 [Pod 部署说明](docs/pod.md) 查看单镜像运行方式。下载 ZIP 后如果文件丢失执行权限，先运行 `chmod +x lab`。

| 你想验证什么 | 命令 | 成功信号 |
| --- | --- | --- |
| 资源、权限与端口预检 | `./lab doctor` | 返回环境 JSON，未启动虚拟机 |
| 原理可行性 | `./lab smoke` | 两个 netns 不同，各自 localhost 正确、回调成功、删除 A 后 B 仍可访问 |
| 已有镜像与上个版本 | `./lab verify images.tar --image myapp:v2 --image-b myapp:v1` | 使用镜像默认入口，两个健康接口均返回 2xx |
| 完整的公开 SDK 示例 | `./lab opensandbox` | 两个实例均通过文件、HTTP、SSE、回调、续期及删除检查 |
| 保留现场 | `./lab up`、`./lab load myapp:v2`、`./lab pair --image myapp:v2 --keep` | 持续运行到 `./lab down` |

`smoke` 内置 Alpine HTTP 探针，构建后断网可跑。程序将结果 JSON 写到 stdout，过程日志写到 stderr。成功返回 0。示例输出节选如下。

```json
{"ok":true,"http":[200,200],"callbacks":["a","b"],"loopback":["a","b"],"deleted_a_b_alive":true}
```

## 用自己的镜像

先在开发机正常拉取或构建镜像。下例的服务应在容器中监听 `0.0.0.0:8080`，并提供 `GET /health`。若只测试一个版本，省略 `--image-b` 即可。

```bash
docker image save -o images.tar myapp:v2 myapp:v1
./lab verify images.tar --image myapp:v2 --image-b myapp:v1 --path /health
```

`verify` 将指定的 tar 只读挂入外层，使用访客 Docker 导入原镜像，启动两个实例，轮询检查并销毁整个实验。每次都从干净的虚拟磁盘启动。如果镜像需要启动参数、文件挂载或复杂网络配置，可进入常驻模式。

```bash
./lab up
./lab load myapp:v2 myapp:v1
./lab pair --image myapp:v2 --image-b myapp:v1 --path /health --keep
./lab docker ps
./lab docker logs --tail 30 podvm-a
./lab exec wget -qO- http://127.0.0.1:18082/health
./lab down
```

- `--port 3000` 调整内部端口。外层始终通过 `127.0.0.1:18081` 和 `127.0.0.1:18082` 访问两个业务实例。
- `--timeout 240` 调整启动和 HTTP 等待预算。镜像导入单独使用 `--load-timeout 900`。可在 `--` 后传入 CMD 覆盖参数。
- `--keep` 在失败时也保留已启动的实例用于排查。重试前用 `./lab docker rm -f podvm-a podvm-b` 清理自己的实验实例，或执行 `./lab down` 后重新开始。
- `./lab docker` 操作虚拟机里的 Docker。Docker 的 bind mount 源路径属于虚拟机，宿主机文件可用 `docker cp` 经 stdin 导入。外部业务依赖默认不可访问。仅在可信网络内按需设置 `LAB_NETWORK=bridge`。
- 第一次尝试大镜像、需要注入环境变量、验证回调或跨架构时，参考 [排查清单](docs/troubleshooting.md)。

## OpenSandbox 集成测试

```bash
./lab opensandbox
```

该命令额外构建示例 Server 和 SDK 客户端，使用公开的 `opensandbox/execd:v1.1.0` 和 `python:3.11-slim`。镜像导入和软件模拟可能耗时数分钟，建议给 Docker Desktop 分配至少 8 GiB 内存。详见 [运行原理、离线准备和接入说明](examples/opensandbox/README.md)。

## 能力边界

- 独立的 loopback 与监听端口不代表禁止实例互访。同一 Docker bridge 上的容器默认可以通过 IP 互访。没有实现 Kubernetes NetworkPolicy、CNI、PVC、调度、预热池或性能仿真。
- 这是可信环境的测试工具。不要运行不可信代码，不要放入生产凭据。QEMU 的 [TCG 安全说明](https://www.qemu.org/docs/master/system/security.html)明确不为这种模式提供安全隔离保证。详见 [安全边界](SECURITY.md)。
- 所有 Pod 内同网络空间的进程都能访问发布到 loopback 的端口。只有运行用户可访问私有控制 socket。拥有该 socket 意味着拥有整个访客系统的控制权。
- 关闭 runner 会丢弃访客写层及已导入的镜像。默认不生成持久数据。

## 开发

```bash
python3 -m unittest discover -s tests -v
./lab build
./lab smoke
```

GitHub Actions 在两种原生 Linux 架构上执行基础测试。OpenSandbox 示例需要额外镜像，单独手动运行。欢迎提交脱敏后的失败阶段、架构、资源限制和最小复现，勿提交真实的镜像包、环境变量或私有日志。

PodVM Lab 自有源码使用 [MIT](LICENSE) 协议。Linux、QEMU、Docker、Alpine 及 OpenSandbox 等依赖各自遵循上游许可证。本仓库的源码包不含依赖二进制。
