#!/usr/bin/env bash
# All input images are public examples. Build/pull on the workstation first.
# Docker commands after 'docker exec "$runner"' target the disposable guest only.
set -euo pipefail
cd "$(dirname "$0")/../.."
export LAB_NAME=${LAB_NAME:-podvm-os-lab}
export LAB_MEMORY=${LAB_MEMORY:-6g}
export LAB_TMP=${LAB_TMP:-3g}
export LAB_CPUS=${LAB_CPUS:-4}
arch=${LAB_ARCH:-$(docker version --format '{{.Server.Arch}}')}
keep=false
case "${1:-}" in --keep) keep=true ;; "") ;; *) echo 'Usage: ./lab opensandbox [--keep]' >&2; exit 2 ;; esac
if [[ ${LAB_OFFLINE:-0} != 1 ]]; then
  for ref in python:3.11-slim opensandbox/execd:v1.1.0; do
    docker image inspect --platform "linux/$arch" "$ref" >/dev/null 2>&1 || docker pull --platform "linux/$arch" "$ref"
  done
  docker build --platform "linux/$arch" -t podvm-lab-os-example:1.2.0 examples/opensandbox
  docker build --platform "linux/$arch" -t podvm-lab-os-client:1.2.0 examples/opensandbox/client
fi

./lab up --ports 18090,40100-40200 --memory 2560 --cpus 3 --timeout 240
runner=$(docker inspect --format '{{.Id}}' "$LAB_NAME")
cleanup_os_lab() {
  if [[ "$keep" == true ]]; then
    echo "Runner retained. Stop with LAB_NAME=$LAB_NAME ./lab down" >&2
  else
    docker stop -t 10 "$runner" >/dev/null || true
  fi
}
trap cleanup_os_lab EXIT
trap 'exit 130' INT TERM
echo "Importing the example images into the guest" >&2
./lab load python:3.11-slim opensandbox/execd:v1.1.0
./lab load podvm-lab-os-example:1.2.0
# This bind mount is resolved by dockerd INSIDE THE GUEST. It never points to
# the workstation or Kubernetes node socket.
docker exec -i "$runner" sh -es <<'SERVER'
umask 077
python3 -c 'import secrets; print(secrets.token_hex(32))' >/tmp/podvm/server.key
export OPENSANDBOX_SERVER_API_KEY="$(cat /tmp/podvm/server.key)"
docker run -d --name example-server --network host --pull=never \
  --env OPENSANDBOX_SERVER_API_KEY \
  --mount type=bind,src=/var/run/docker.sock,dst=/var/run/docker.sock \
  podvm-lab-os-example:1.2.0
for i in $(seq 1 240); do
    if wget -q -T 3 -O- http://127.0.0.1:18090/health 2>/dev/null | grep -q healthy; then
        echo "OpenSandbox server ready"
        exit 0
    fi
    sleep 1
done
echo "Server did not become ready. Inspect guest container example-server." >&2
exit 1
SERVER
# Pass the ephemeral key via stdin only, keeping it out of CLI arguments and logs.
docker exec "$runner" cat /tmp/podvm/server.key | docker run --platform "linux/$arch" --rm -i --network "container:$runner" \
  --cap-drop ALL --security-opt no-new-privileges --read-only --tmpfs /tmp:noexec,nosuid,nodev,size=64m \
  podvm-lab-os-client:1.2.0
