#!/bin/sh
# PID 1 in the emulated Linux machine. These mounts never take place in the Pod.
set -eu
export PATH=/sbin:/bin:/usr/sbin:/usr/bin HOME=/root
shutdown_guest() {
    trap - EXIT
    echo "podvm: guest shutting down"
    if [ -f /run/docker.log ]; then tail -12 /run/docker.log; fi
    sync
    poweroff -f
    sleep 30
}
trap shutdown_guest EXIT
mount -o remount,rw /dev/vda /
mount -t tmpfs tmpfs /run
mkdir -p /dev/pts /dev/shm /sys/fs/cgroup /var/lib/docker
mount -t devpts devpts /dev/pts 2>/dev/null || :
mount -t tmpfs tmpfs /dev/shm
mount -t cgroup2 none /sys/fs/cgroup
for m in virtio_rng virtio_net overlay bridge veth br_netfilter nf_nat nft_chain_nat nft_compat iptable_nat xt_MASQUERADE; do
    modprobe "$m" 2>/dev/null || :
done
ip link set lo up
ip link set eth0 up
ip addr add 10.0.2.15/24 dev eth0
ip route add default via 10.0.2.2
echo 1 >/proc/sys/net/ipv4/ip_forward
echo 'nameserver 10.0.2.3' >/etc/resolv.conf
if grep -qw podvm_trace /proc/cmdline; then
    # The smoke test contains only the public fixtures. Emit counters, never
    # process arguments, image metadata, credentials, or Docker log payloads.
    (
        while :; do
            # BusyBox read consumes some proc sysctls one byte at a time.
            # A short read must never kill the diagnostic loop.
            uptime=$(cut -d' ' -f1 /proc/uptime || echo unknown)
            load=$(cut -d' ' -f1 /proc/loadavg || echo unknown)
            tasks=$(cut -d' ' -f4 /proc/loadavg || echo unknown)
            entropy=$(cat /proc/sys/kernel/random/entropy_avail 2>/dev/null || echo unknown)
            count=$(ls -d /var/lib/docker/containers/*/ 2>/dev/null | wc -l)
            echo "podvm: guest uptime=$uptime load=$load tasks=$tasks entropy=$entropy containers=$count"
            sleep 15
        done
    ) &
fi
echo 'podvm: starting guest Docker'
dockerd --log-level warn --storage-driver overlay2 --feature containerd-snapshotter=false \
    --exec-opt native.cgroupdriver=cgroupfs >/run/docker.log 2>&1 &
daemon=$!
for i in $(seq 1 60); do
    kill -0 "$daemon"
    if [ -S /var/run/docker.sock ] && docker info >/dev/null 2>&1; then break; fi
    sleep 1
done
docker import -c 'ENTRYPOINT ["/bin/sh","/probe.sh"]' /probe.tar podvm-probe:local >/dev/null
# Only the QEMU edge interface can deliver control traffic. The host end is a
# private Unix socket. The Docker bridge must never reach this guest-only relay.
echo 'podvm: starting control relay'
# Docker exec half-closes stdin before the command returns. Allow time for output.
exec socat -t 300 TCP4-LISTEN:2376,bind=10.0.2.15,so-bindtodevice=eth0,range=10.0.2.2/32,reuseaddr,fork UNIX-CONNECT:/var/run/docker.sock
