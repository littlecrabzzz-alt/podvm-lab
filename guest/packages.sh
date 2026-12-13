#!/bin/sh
set -eu
if [ -n "$APK_MIRROR" ]; then
    sed -i "s|https://dl-cdn.alpinelinux.org/alpine|$APK_MIRROR|g" /etc/apk/repositories
fi
case "$TARGETARCH/$(apk --print-arch)" in
    arm64/aarch64|amd64/x86_64) ;;
    *) echo 'Architecture mismatch, retry with docker build --pull and a supported platform' >&2; exit 1 ;;
esac
apk add --no-cache linux-virt qemu-img e2fsprogs
mkdir -p /out /guest/etc/apk /fixture/bin /fixture/lib
cp -a /etc/apk/keys /etc/apk/repositories /guest/etc/apk/
apk --root /guest --initdb --no-cache add alpine-baselayout alpine-release busybox busybox-extras \
    docker-engine docker-cli iptables iproute2 kmod socat ca-certificates
cp -r /lib/modules /guest/lib/
