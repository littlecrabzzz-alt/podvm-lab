# OpenSandbox 1.2.0 integration

测试使用官方 Python SDK 1.2.0、Server 1.2.0 和 execd v1.1.0。两个自定义 HTTP 进程运行在同一原版 Python 镜像的不同实例中，以文件写入、真实 SSE 事件与反向 HTTP 回调验证请求路由。请使用与本机 Docker Engine 同架构的镜像。

```bash
./lab build
./lab opensandbox
```

脚本默认在完成或失败时删除专用 runner。排查时可以保留。

```bash
./lab opensandbox --keep
export LAB_NAME=podvm-os-lab
./lab docker ps -a
./lab docker logs --tail 30 example-server
./lab exec wget -qO- http://127.0.0.1:18090/health
./lab down
```

**架构和边界**

- 外层运行一个无特权 runner。工作站上的一次性 SDK 客户端使用该 runner 的 network namespace，模拟同 Pod 调用方。它通过 stdin 接收临时密钥，结束即删除。
- QEMU 内部的 Docker 启动 Server，Server 使用访客的 host 网络和访客的 Docker socket。工作站及 K8s 节点的 socket 不挂载进 runner。
- 业务 Sandbox 仍使用 bridge，各自监听 8080。外层只在 loopback 上转发 18090 和 40100–40200。Server 在访客内探测和分配端口，避免同一网络空间中的预绑定冲突。
- SDK 使用 `127.0.0.1:18090`。客户端保留 `get_endpoint` 返回的端口、路径前缀和 headers。沙箱通过 `10.0.2.2:19090` 回调客户端。给现有 SDK 接入时，使用独立生成的短期测试密钥，勿记录或提交密钥。
- 两个实例都写入和读取 /tmp/marker，SDK 再分别访问标记和事件接口，续期 B，删除 A，重新验证 B，最后回收所有已创建实例。SSE 检查事件内容和顺序，不测流式延迟。
- 本例使用公开的 Python HTTP 服务。测试真实产品时仍需核对生产启动命令、挂载、镜像架构、初始化时序、回调鉴权、池相关扩展和定制 SDK。访客 Docker 不能验证 Kubernetes 控制器的预热分配。

**离线模式**

首次联网运行依赖 Docker Hub 和 PyPI。完成后可将下列同架构镜像从构建机导出，经批准转移到离线工作站。

```bash
docker image save -o lab-os.tar podvm-lab:local podvm-lab-os-example:1.2.0 \
  podvm-lab-os-client:1.2.0 python:3.11-slim opensandbox/execd:v1.1.0
# On the offline workstation
docker image load -i lab-os.tar
LAB_OFFLINE=1 ./lab opensandbox
```

`LAB_OFFLINE=1` 跳过示例镜像的拉取与构建。当前实现保留了每次从干净磁盘导入镜像的行为。复用已有 runner 做多轮验证，可降低导入开销。

参考 [OpenSandbox 单机网络](https://open-sandbox.ai/architecture/network/single-host-network) 和 [服务端配置](https://github.com/opensandbox-group/OpenSandbox/blob/main/server/configuration.md)。上游 main 会变化，请对照实际使用的版本。
