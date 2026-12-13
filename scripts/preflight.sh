#!/bin/sh
# This can be pasted into an existing Pod. No writes, configuration or cluster access.
set -eu
printf 'kernel='; uname -sr
printf 'arch='; uname -m
printf 'uid='; id -u
if [ -r /proc/self/status ]; then
    grep -E '^(CapEff|NoNewPrivs|Seccomp):' /proc/self/status || :
fi
for key in memory.max cpu.max pids.max; do
    if [ -r "/sys/fs/cgroup/$key" ]; then
        printf '%s=' "$key"; cat "/sys/fs/cgroup/$key"
    fi
done
if [ -w /tmp ]; then echo 'tmp_writable=yes'; else echo 'tmp_writable=no'; fi
df -Pk /tmp | tail -1 | awk '{print "tmp_free_kib="$4}'
for path in /dev/kvm /dev/net/tun /dev/fuse; do
    if [ -c "$path" ]; then echo "$path=present"; else echo "$path=absent"; fi
done
if command -v unshare >/dev/null 2>&1; then
    if unshare -Urnm true 2>/dev/null; then
        echo 'optional_user_net_mount_ns=allowed'
    else
        echo 'optional_user_net_mount_ns=unavailable'
    fi
else
    echo 'optional_user_net_mount_ns=untested'
fi
echo 'Device and namespace checks are informational. Run smoke to exercise TCG.'
