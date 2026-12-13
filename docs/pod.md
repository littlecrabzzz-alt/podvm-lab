# 单 Pod 试跑

## 1. 用现有 Pod 预检

在原来的普通 Pod 中执行 `sh scripts/preflight.sh`。它只读出内核架构、设备和资源限制，并尝试创建一次临时 namespace。缺少 KVM、TUN 或禁止 unshare 时仍然可以尝试 TCG。真正的可行性由烟雾测试判定。

## 2. 在公司电脑或 CI 制作运行镜像

只在有构建权限的环境中操作 Docker。以下命令只构建，不推送。

```bash
LAB_ARCH=amd64 LAB_IMAGE=podvm-lab:0.1.0 ./lab build
```

如果节点是 ARM64，用 `LAB_ARCH=arm64`。可通过 `./lab build --build-arg APK_MIRROR=https://mirror.example.com/alpine` 设置包含 Alpine v3.23 和 v3.24 的镜像站。受限网络还可以通过 `GUEST_BASE` 和 `RUNNER_BASE` 两个 Docker 构建参数传入内部镜像仓库地址。请保留各自的 Alpine 版本。

## 3. 用平台现有流程启动

将镜像通过团队认可的流程交给仿真平台，无须在 Pod 中写入 kubeconfig。若只允许指定镜像，默认命令就是 `smoke`。若支持参数，参考 [Job 示例](../examples/smoke-job.yaml)，替换镜像地址。使用 `generateName` 的 Job 需要由有权限的部署方创建。

| 配置 | 建议起点 |
| --- | --- |
| 进程 | UID 65534，默认 seccomp，drop ALL，allowPrivilegeEscalation=false |
| 资源 | 基础测试 2 CPU、3 GiB 内存、1 GiB 临时磁盘 |
| 临时目录 | 可写的 /tmp，可用磁盘型 emptyDir，允许 noexec。镜像文件在 /opt/podvm |
| 运行 | 不需要 /dev/kvm、/dev/net/tun、Docker socket、hostNetwork 或服务账号 |
| 网络 | 仅 loopback 即可完成 smoke，集群侧出站限制需由平台另行配置 |

Pod 日志出现 `"ok": true` 且进程退出码为 0 表示基础测试通过。对于要求进程常驻的平台，改为 `serve`，再用 `docker version` 在 runner 容器内探测访客 Docker。CLI 的 DOCKER_HOST 已指向访客系统。

## 4. 在没有终端的 Pod 内运行自定义镜像

将同架构 `docker image save` 产出的 tar 作为文件挂到 `/inputs/images.tar`，确保 UID 65534 可读。如果不能挂载文件，可以在公司内部的独立私有构建目录制作一个临时派生镜像。

```dockerfile
FROM podvm-lab:0.1.0
COPY --chown=65534:65534 --chmod=0400 images.tar /inputs/images.tar
CMD ["verify", "--archive", "/inputs/images.tar", "--image", "myapp:v2", "--image-b", "myapp:v1", "--path", "/health", "--timeout", "240"]
```

该派生镜像包含原始业务镜像的全部内容，只能走内部受控分发。不要把 tar 放进本项目的公共仓库，也不要复制凭据。若业务应用使用环境文件，可由平台挂载后通过 `--env-file /inputs/test.env` 传给两个实例。

## 5. 在同一个 Pod 中调用

`serve` 模式下，其他同 Pod 进程直接使用 `127.0.0.1:18081` 和 `127.0.0.1:18082`。访客里的 `localhost` 只表示自己。沙箱回调 Pod 内的测试服务时用 `10.0.2.2:<port>`，该地址来自 [QEMU 用户态网络](https://www.qemu.org/docs/master/system/devices/net.html)。

需要更多实例可配置 `serve --ports 18081-18090`，用 runner 内的 Docker CLI 在访客发布对应端口。保留独立网络命名空间时，业务实例不要设置 host 网络。多容器 Pod 仍共享外层端口，注意避开其他组件的监听端口。

完整 OpenSandbox 示例目前通过工作站启动器编排。它需要额外的镜像、访客 Server 和 SDK 客户端。迁入已有业务 Pod 时，按 [OpenSandbox 说明](../examples/opensandbox/README.md) 复用现有 SDK。
