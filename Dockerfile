# Build on a workstation or in CI. The final container needs neither a daemon nor KVM.
ARG GUEST_BASE=alpine:3.23@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2
ARG RUNNER_BASE=alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf
FROM ${GUEST_BASE} AS disk
ARG APK_MIRROR=""
ARG TARGETARCH
COPY guest/packages.sh /build/packages.sh
RUN sh /build/packages.sh
ARG DISK_MIB=8192
COPY guest/ /build/
RUN sh /build/build.sh

FROM ${RUNNER_BASE} AS base
ARG APK_MIRROR=""
COPY --from=disk /out/arch /opt/podvm/arch
RUN set -eux; \
    if [ -n "$APK_MIRROR" ]; then sed -i "s|https://dl-cdn.alpinelinux.org/alpine|$APK_MIRROR|g" /etc/apk/repositories; fi; \
    apk add --no-cache "qemu-system-$(cat /opt/podvm/arch)" qemu-img docker-cli python3 ca-certificates; \
    if [ "$(cat /opt/podvm/arch)" = x86_64 ]; then apk add --no-cache seabios; fi
COPY --from=disk /out/ /opt/podvm/
ENV HOME=/tmp/podvm DOCKER_HOST=unix:///tmp/podvm/docker.sock PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 65534:65534
WORKDIR /opt/podvm

FROM base AS runner
COPY --chmod=755 runtime/podvm.py /usr/local/bin/podvm
ENTRYPOINT ["podvm"]
CMD ["smoke"]
