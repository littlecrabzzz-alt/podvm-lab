# 试跑结果怎么判读

## v0.1.0 验证记录

| 环境 | 已观察到的结果 |
| --- | --- |
| Linux AMD64，GitHub 托管机器 | [双实例自检通过](https://github.com/littlecrabzzz-alt/podvm-lab/actions/runs/49126290744/job/151118699536)，该次自检约 24 秒。不同轮次耗时浮动明显 |
| ARM64，Docker Desktop | 基础自检、双版本 Python 服务和 OpenSandbox 1.2.0 示例均通过。预先缓存镜像的 SDK 示例仍需导入镜像，单次约 3 分 22 秒 |
| Linux ARM64，GitHub 托管机器 | [已复现超时](https://github.com/littlecrabzzz-alt/podvm-lab/actions/runs/49126290744/job/151118699236)。Docker 已能响应，第一条 run 成功，第二条超过 240 秒。尚未确定根因 |

这些是功能实验，测试镜像来自公开仓库或本地最小示例。没有验证任何特定业务镜像、集群准入策略或实际 Kubernetes 运行环境。请先用相同条件重复自检，再测真实工作负载。

建议按顺序记录阶段、返回码、JSON、CPU 和内存上限、架构与实际耗时。请把镜像名、地址、路径、业务数据和凭据留在内部。

| 失败位置 | 优先检查 |
| --- | --- |
| 构建时拉取失败 | Docker Hub、Alpine main/community 和 PyPI 可达性。先构建基础镜像，OpenSandbox 是独立步骤 |
| Architecture mismatch | 清楚区分运行 Pod 与开发机架构，使用匹配的 LAB_ARCH，必要时用 ./lab build --pull 重新解析 manifest |
| doctor 失败 | /tmp 可写、/tmp/podvm 由本人独占且权限 0700、loopback 端口未占用、CPU 与 cgroup 内存 |
| QEMU 进程提前退出 | 查看 stderr 中的首条 QEMU 错误，检查平台是否允许 JIT、匿名可执行内存和足够的文件描述符。不要直接提升 Pod 权限 |
| guest Docker ping 超时 | 查看是否出现 starting guest Docker 和 starting control relay。确认内核、initrd、访客架构及 CPU 限制，尝试 --timeout 240 |
| 退出码 137 | 检查平台 OOMKilled 和内存上限。tmpfs 写层也计入内存。大镜像优先选磁盘型 emptyDir |
| tar 导入失败 | 检查 docker save 格式、镜像架构、可读权限和空间。docker export 会丢失原始镜像配置 |
| pair 或 verify 得到状态 0 | 进程退出、端口错误、响应延迟、只监听容器 loopback 均可能导致无响应。保留现场并检查 docker logs |
| HTTP 401、403 或 404 | 改用服务提供的未鉴权健康接口。需要业务签名或完整协议时，用自有客户端 |
| 回调失败 | 先查 sandbox 到 10.0.2.2 的地址和端口，再查外层服务是否允许访问。禁用外部网络也会影响真实外部依赖和 DNS |
| SDK 在 /ping 初期重试 | execd 可能尚未就绪。观察最终结果。持续超时时检查端口范围、请求头、代理前缀和 execd 架构 |

## 两层资源预算

默认访客内存 1152 MiB、2 vCPU，虚拟盘逻辑容量 8192 MiB。工作站启动器外层默认上限 4 GiB、2 CPU，/tmp 使用上限 2 GiB 的 tmpfs。大镜像的 tar、解压层、容器写层和磁盘元数据都会消耗空间。下面是一组可调参数，按实际资源修改。

默认 --timeout 240 分别作用于访客引导、各项容器命令和 HTTP 就绪轮询。导入归档另计。若控制台提示 docker run exceeded，可结合各阶段耗时判断是否需要增加预算。受限 CPU 场景也可试 --cpus 1。

smoke 每隔约 15 秒输出一次访客 uptime、负载、任务数、可用熵和容器目录数量。如果宿主机已等待很久而访客运行时间几乎没有变化，请先检查软件模拟和 CPU 配额。若时间正常推进但容器数没有变化，请优先检查 Docker 控制链路。这些信号只提供排查方向。ARM64 使用 Cortex-A72 指令集基线，请确认应用二进制适配。

```bash
./lab build --build-arg DISK_MIB=16384
LAB_MEMORY=8g LAB_TMP=4g LAB_CPUS=4 ./lab up --memory 3072 --cpus 3 --timeout 240
./lab load myapp:v2
./lab pair --image myapp:v2 --path /health --timeout 240 --keep
./lab docker ps -a
./lab docker logs --tail 40 podvm-a
./lab down
```

`LAB_MEMORY` 和 `LAB_TMP` 只影响新建的外层容器，`--memory` 单位为 MiB。可以把 `--env-file` 指向 runner 内的文件，例如 `./lab exec sh -c 'umask 077; cat >/tmp/test.env' <local/test.env`，然后给 pair 传 `--env-file /tmp/test.env`。只使用可信测试凭据。

## 内网和离线准备

工作站需预装本地 Docker Engine 与 BuildKit。Docker Desktop 的 Linux 引擎可用。只有源码压缩包时，首次构建仍需获取基础镜像和软件包。可以在允许联网的构建机打包**同架构**的成品镜像，在批准的离线环境使用 `docker image load` 导入。

```bash
./lab build
docker image save -o runner.tar podvm-lab:local
# On the offline workstation
docker image load -i runner.tar
./lab smoke
```

版本对比只使用本地已加载的镜像，所有启动命令都显式禁止业务镜像自动拉取。一个工作站可通过不同的 `LAB_NAME` 运行多个独立实验。不要让两个 runner 共享同一个可写目录。
