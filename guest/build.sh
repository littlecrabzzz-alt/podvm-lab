#!/bin/sh
set -eu
case "$DISK_MIB" in ''|*[!0-9]*) exit 2;; esac
test "$DISK_MIB" -ge 1024
cp /build/init.sh /guest/init
chmod +x /guest/init
# Build an offline test rootfs using the same signed Alpine packages as the guest.
cp /guest/bin/busybox /guest/bin/busybox-extras /fixture/bin/
cp /guest/lib/ld-musl-*.so.1 /fixture/lib/
ln -s busybox /fixture/bin/sh
ln -s busybox-extras /fixture/bin/httpd
for tool in wget readlink sleep mkdir cat nc; do ln -s busybox /fixture/bin/"$tool"; done
cp /build/probe.sh /fixture/probe.sh
tar -C /fixture -cf /guest/probe.tar .

apk --print-arch > /out/arch
kernel=/boot/vmlinuz-virt
case "$(cat /out/arch)" in
    x86_64) cp "$kernel" /out/kernel ;;
    aarch64)
        # The arm64 EFI zboot header records the offset and size of its gzip payload.
        offset=$(od -An -j8 -N4 -tu4 "$kernel")
        length=$(od -An -j12 -N4 -tu4 "$kernel")
        tail -c +$((offset+1)) "$kernel" | head -c "$((length))" | gzip -dc > /out/kernel
        ;;
    *) echo 'Unsupported guest architecture' >&2; exit 1 ;;
esac
test -s /out/kernel
cp /boot/initramfs-virt /out/initrd
truncate -s "$((DISK_MIB * 1048576))" /guest.raw
mkfs.ext4 -q -F -d /guest /guest.raw
qemu-img convert -O qcow2 /guest.raw /out/guest.qcow2
chmod 644 /out/*
