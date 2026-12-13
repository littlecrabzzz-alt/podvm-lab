#!/usr/bin/env python3
"""Run a disposable Linux/Docker guest under QEMU. For trusted tests only."""

import argparse
import contextlib
import http.client
import http.server
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time

ASSETS = Path("/opt/podvm")
HOME = Path("/tmp/podvm")
SOCK = HOME / "docker.sock"
DEFAULT_PORTS = "18081,18082"
CALLBACK = 19090
LOOPBACK = "127.0.0.1"
LABELS = ("a", "b")
LOCAL_IMAGE = "podvm-probe:local"


class Failure(Exception):
    """An operator-facing error that must never include private request data."""


def log(msg):
    print(f"podvm: {msg}", file=sys.stderr, flush=True)


def parse_ports(spec):
    out = []
    for part in spec.split(","):
        ends = part.split("-")
        if len(ends) > 2 or not all(v.isascii() and v.isdecimal() for v in ends):
            raise Failure("expected port numbers or inclusive ranges, e.g. 18081,18082,40100-40200")
        start, stop = int(ends[0]), int(ends[-1])
        if not 1024 <= start <= stop <= 65535 or stop - start >= 256:
            raise Failure("ports must be between 1024 and 65535, use at most 256 ports")
        for port in range(start, stop + 1):
            if port in out or len(out) >= 256:
                raise Failure("duplicate port or too many forwards")
            out.append(port)
    return out


def run(args, timeout=90, detail=False):
    try:
        proc = subprocess.run(args, capture_output=True, timeout=timeout, text=True,
                              errors="replace", check=False)
    except subprocess.TimeoutExpired as exc:
        raise Failure(f"{args[0]} {args[1]} exceeded {timeout}s") from exc
    if proc.returncode:
        hint = proc.stderr.strip()[-500:] if detail else "check the image, command and guest Docker logs"
        raise Failure(f"{args[0]} {args[1]} failed ({proc.returncode}), {hint}")
    return proc.stdout.strip()


def docker(*args, timeout):
    # Never log arguments. They can contain user commands, image names or test env.
    started = time.monotonic()
    try:
        return run(["docker", *args], timeout=timeout)
    finally:
        log(f"guest docker {args[0]} took {time.monotonic() - started:.2f}s")


def port_check(ports):
    for port in ports:
        try:
            with socket.socket() as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((LOOPBACK, port))
        except OSError as exc:
            raise Failure(f"loopback port {port} unavailable ({exc.strerror})") from exc


def doctor(ports, memory):
    arch = (ASSETS / "arch").read_text().strip()
    if arch not in ("aarch64", "x86_64"):
        raise Failure("unsupported guest architecture")
    for program in ("docker", "qemu-img", f"qemu-system-{arch}"):
        if not shutil.which(program):
            raise Failure("missing " + program)
    for name in ("kernel", "initrd", "guest.qcow2"):
        if not os.access(ASSETS / name, os.R_OK):
            raise Failure("unreadable asset " + name)
    HOME.mkdir(mode=0o700, exist_ok=True)
    info = HOME.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise Failure("use a private /tmp/podvm directory owned by the runtime UID with mode 0700")
    if not os.access(HOME, os.W_OK):
        raise Failure("mount writable scratch space at /tmp")
    free = shutil.disk_usage(HOME).free // (1024 * 1024)
    if free < 128:
        raise Failure("less than 128 MiB of writable scratch space")
    port_check(ports)
    status = Path("/proc/self/status").read_text().splitlines()
    result = {"arch": platform.machine(), "guest": arch, "uid": os.getuid(),
              "free_mib": free, "vm_mib": memory, "ports_checked": len(ports),
              "kvm_present": Path("/dev/kvm").exists(),
              "tun_present": Path("/dev/net/tun").exists()}
    result.update({k: v.strip() for k, v in (s.split(":", 1) for s in status if ":" in s)
                   if k in ("Seccomp", "CapEff", "NoNewPrivs")})
    cg = Path("/sys/fs/cgroup/memory.max")
    if cg.exists():
        limit = cg.read_text().strip()
        if limit.isdigit():
            result["cgroup_mib"] = int(limit) // 1048576
            if result["cgroup_mib"] <= memory + 128:
                log("low cgroup memory headroom, account for QEMU and any memory-backed disk")
    return result


def qemu_command(arch, memory, cpus, ports, trace=False):
    machine, console = {"aarch64": ("virt", "ttyAMA0"), "x86_64": ("q35", "ttyS0")}[arch]
    cpu = "cortex-a72" if arch == "aarch64" else "max"
    network = f"user,id=lan,hostfwd=unix:{SOCK}-:2376"
    network += "".join(f",hostfwd=tcp:127.0.0.1:{p}-:{p}" for p in ports)
    return [
        f"qemu-system-{arch}", "-machine", f"{machine},accel=tcg", "-cpu", cpu,
        "-smp", str(cpus), "-m", f"{memory}M", "-nodefaults", "-display", "none",
        "-monitor", "none", "-serial", "stdio", "-no-reboot",
        "-kernel", str(ASSETS / "kernel"), "-initrd", str(ASSETS / "initrd"),
        "-append", f"console={console} root=/dev/vda rootfstype=ext4 rw "
                   "modules=virtio_blk,virtio_pci,ext4 init=/init quiet panic=1"
                   + (" podvm_trace" if trace else ""),
        "-object", "rng-random,id=random0,filename=/dev/urandom",
        "-device", "virtio-rng-pci,rng=random0",
        "-drive", f"file={HOME}/overlay.qcow2,format=qcow2,if=none,id=hd0",
        "-device", "virtio-blk-pci,drive=hd0",
        "-device", "virtio-net-pci,netdev=lan,romfile=", "-netdev", network,
    ]


def ping():
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(2)
            s.connect(str(SOCK))
            s.sendall(b"GET /_ping HTTP/1.1\r\nHost: docker\r\nConnection: close\r\n\r\n")
            response = http.client.HTTPResponse(s)
            response.begin()
            return response.status == 200 and response.read(8) == b"OK"
    except (OSError, http.client.HTTPException):
        return False


@contextlib.contextmanager
def machine(args, settings, ports):
    # Always boot from a clean backing image. No shared host Docker socket.
    import fcntl
    with (HOME / "instance.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Failure("a VM is already using this work directory") from exc
        overlay = HOME / "overlay.qcow2"
        overlay.unlink(missing_ok=True)
        SOCK.unlink(missing_ok=True)
        run(["qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b",
             str(ASSETS / "guest.qcow2"), str(overlay)], detail=True)
        cmd = qemu_command(settings["guest"], args.memory, args.cpus, ports,
                           trace=args.mode == "smoke")
        vm = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=sys.stderr, stderr=sys.stderr)
        try:
            deadline = time.monotonic() + args.timeout
            while not ping():
                if vm.poll() is not None:
                    raise Failure(f"QEMU exited during boot ({vm.returncode}), see the guest console")
                if time.monotonic() > deadline:
                    raise Failure("guest Docker ping timed out, check guest console and resource limits")
                time.sleep(0.5)
            log("ready, guest Docker is available at " + str(SOCK))
            yield vm
        finally:
            if vm.poll() is None:
                vm.terminate()
                try:
                    vm.wait(6)
                except subprocess.TimeoutExpired:
                    vm.kill()
                    vm.wait()
            SOCK.unlink(missing_ok=True)
            overlay.unlink(missing_ok=True)


def request(port, path, timeout=3, read_marker=True):
    conn = http.client.HTTPConnection(LOOPBACK, port, timeout=timeout)
    try:
        conn.request("GET", path, headers={"Connection": "close"})
        response = conn.getresponse()
        return response.status, response.read(64).strip() if read_marker else b""
    except (OSError, http.client.HTTPException):
        return 0, b""
    finally:
        conn.close()


def await_pair(ports, path, timeout, check_labels):
    started = time.monotonic()
    deadline = started + timeout
    next_check = started + 12
    while True:
        answers = [request(p, path, timeout=10, read_marker=check_labels) for p in ports]
        if all(200 <= status < 300 for status, _ in answers):
            if check_labels and [v for _, v in answers] != [b"a", b"b"]:
                raise Failure("wrong response from one or both published ports")
            log(f"both HTTP endpoints ready after {time.monotonic() - started:.2f}s")
            return [status for status, _ in answers]
        if check_labels and time.monotonic() >= next_check:
            states = docker("inspect", "--format", "{{.State.Status}}/{{.State.ExitCode}}",
                            "probe-a", "probe-b", timeout=timeout).splitlines()
            log(f"HTTP statuses {[s for s, _ in answers]}, guest states {states}")
            if any(state.startswith(("exited/", "dead/")) for state in states):
                raise Failure(f"the HTTP probes stopped before readiness: {states}")
            next_check = time.monotonic() + 30
        if time.monotonic() > deadline:
            statuses = [status for status, _ in answers]
            raise Failure(f"HTTP readiness timed out, last statuses {statuses} (0 means no response)")
        time.sleep(0.5)


@contextlib.contextmanager
def callbacks():
    seen = set()
    token = secrets.token_hex(16)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            label = self.path.rsplit("/", 1)[-1]
            if label not in LABELS or self.path != f"/{token}/{label}":
                self.send_error(404)
                return
            seen.add(label)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok\n")

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer((LOOPBACK, CALLBACK), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://10.0.2.2:{CALLBACK}/{token}", seen
        finally:
            server.shutdown()
            worker.join()


def smoke(timeout):
    """Everything uses a scratch VM. A failing smoke test cannot leave guest resources."""
    ports = [18081, 18082]
    with callbacks() as (url, seen):
        for label, port in zip(LABELS, ports):
            docker("run", "-d", "--pull=never", "--name", f"probe-{label}",
                   "-e", "LABEL=" + label, "-e", "CALLBACK=" + url,
                   "-p", f"{port}:8080", LOCAL_IMAGE, timeout=timeout)
        statuses = await_pair(ports, "/", timeout, True)
        namespaces = {}
        for label in LABELS:
            name = f"probe-{label}"
            result = docker("exec", name, "/bin/sh", "-ec",
                            'readlink /proc/self/ns/net; wget -T 30 -qO- http://127.0.0.1:8080/; '
                            'wget -T 30 -qO- "$CALLBACK/$LABEL" >/dev/null || '
                            'wget -T 30 -qO- "$CALLBACK/$LABEL" >/dev/null',
                            timeout=timeout)
            parts = result.splitlines()
            if len(parts) != 2 or not parts[0].startswith("net:[") or parts[1] != label:
                raise Failure("unexpected localhost or network namespace")
            namespaces[label] = parts[0]
            if label not in seen:
                raise Failure(f"missing callback from {name}")
        if len(set(namespaces.values())) != 2:
            raise Failure("the network namespaces are shared")
        docker("rm", "-f", "probe-a", timeout=timeout)
        if request(ports[0], "/")[0] != 0 or request(ports[1], "/", timeout=10) != (200, b"b"):
            raise Failure("deleting A did not leave B independently available")
        return {"http": statuses, "netns": namespaces, "callbacks": sorted(seen),
                "loopback": ["a", "b"], "deleted_a_b_alive": True}


def pair(args):
    if not args.path.startswith("/") or args.path.startswith("//") or any(
            ord(c) <= 32 or ord(c) > 126 for c in args.path):
        raise Failure("provide a relative HTTP path beginning with /")
    images = (args.image, args.image_b or args.image)
    if any(not image or image.startswith("-") for image in images):
        raise Failure("invalid image reference")
    ports = [18081, 18082]
    ids = []
    try:
        for index, image in enumerate(images):
            flags = ["--pull=never", "-p", f"{ports[index]}:{args.port}"]
            if args.env_file:
                flags += ["--env-file", args.env_file]
            command = args.command
            if command[:1] == ["--"]:
                command = command[1:]
            ids.append(docker("run", "-d", "--name", "podvm-" + LABELS[index],
                              *flags, image, *command, timeout=args.timeout))
        return {"http": await_pair(ports, args.path, args.timeout, False),
                "published": ports, "keep": args.keep}
    finally:
        if ids and not args.keep:
            docker("rm", "-f", *ids, timeout=args.timeout)


def parse_args():
    root = argparse.ArgumentParser(description=__doc__)
    modes = root.add_subparsers(dest="mode", required=True)
    for mode in ("smoke", "doctor", "serve", "pair", "verify"):
        p = modes.add_parser(mode)
        p.add_argument("--timeout", type=int, default=240,
                       help="seconds per guest boot, Docker operation or readiness check")
        if mode in ("serve", "verify"):
            p.add_argument("--archive", action="append", default=[], required=mode == "verify",
                           help="load a docker save tar from the runner into guest Docker")
            p.add_argument("--load-timeout", type=int, default=900)
        if mode in ("pair", "verify"):
            p.add_argument("--image", required=True)
            p.add_argument("--image-b")
            p.add_argument("--path", default="/")
            p.add_argument("--port", type=int, default=8080)
            p.add_argument("--env-file")
            p.set_defaults(keep=False)
            if mode == "pair":
                p.add_argument("--keep", action="store_true")
            p.add_argument("command", nargs=argparse.REMAINDER)
        if mode != "pair":
            p.add_argument("--memory", type=int, default=1152, help="guest MiB")
            p.add_argument("--cpus", type=int, default=2)
            if mode in ("serve", "doctor"):
                p.add_argument("--ports", default=DEFAULT_PORTS)
    args = root.parse_args()
    if min(args.timeout, getattr(args, "load_timeout", 1)) < 1 or not 1 <= getattr(args, "port", 8080) <= 65535:
        root.error("invalid timeout or port")
    if getattr(args, "memory", 1152) < 512 or not 1 <= getattr(args, "cpus", 2) <= 32:
        root.error("use at least 512 MiB and 1 to 32 vCPUs")
    return args


def main():
    args = parse_args()
    os.environ["DOCKER_HOST"] = "unix://" + str(SOCK)
    for name in ("DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
        os.environ.pop(name, None)
    os.umask(0o077)
    started = time.monotonic()
    report = {"mode": args.mode, "ok": False}
    try:
        if args.mode == "pair":
            if not ping():
                raise Failure("start 'podvm serve' first and run pair in the same container")
            report.update(pair(args))
        else:
            for item in getattr(args, "archive", []):
                if not Path(item).is_file() or not os.access(item, os.R_OK):
                    raise Failure("image archive missing or unreadable by the runtime UID")
            ports = parse_ports(getattr(args, "ports", DEFAULT_PORTS))
            checks = ports + ([CALLBACK] if args.mode == "smoke" else [])
            settings = doctor(checks, args.memory)
            settings["vcpus"] = args.cpus
            report["environment"] = settings
            if args.mode != "doctor":
                with machine(args, settings, ports) as vm:
                    report["boot_s"] = round(time.monotonic() - started, 2)
                    for item in getattr(args, "archive", []):
                        log("loading an image archive into the guest")
                        docker("load", "-q", "-i", item, timeout=args.load_timeout)
                    if getattr(args, "archive", []):
                        report["loaded_at_s"] = round(time.monotonic() - started, 2)
                    if args.mode == "smoke":
                        report.update(smoke(args.timeout))
                    elif args.mode == "verify":
                        report.update(pair(args))
                    else:
                        print(json.dumps({"ready": True, "ports": ports, "socket": str(SOCK)}))
                        raise Failure(f"QEMU exited unexpectedly ({vm.wait()})")
        report["ok"] = True
    except (Failure, OSError, ValueError) as exc:
        report["error"] = str(exc)
    report["elapsed_s"] = round(time.monotonic() - started, 2)
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    def terminate(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    sys.exit(main())
