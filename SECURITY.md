# Security boundary

Use this lab for trusted images and trusted test inputs. QEMU TCG is software emulation and is [outside QEMU's virtualization security guarantees](https://www.qemu.org/docs/master/system/security.html).

- Never mount a workstation or node Docker socket in the runner. The CLI uses a private Unix socket created by QEMU under /tmp/podvm. Within the guest only, a relay accepts traffic on the emulated edge interface from the virtual gateway. The optional OpenSandbox example grants its server access to the guest daemon.
- The launcher disables external networking by default. Running a Pod in Kubernetes can still provide network access. Apply the environment's egress policy and omit service account tokens, production secrets and unrelated workloads.
- Sandbox loopback spaces are distinct. The Docker bridge permits peer traffic and the QEMU gateway permits callbacks to the runner. Neither mechanism protects a service from a malicious peer. Run only trusted processes alongside the runner.
- Avoid command line secrets. Treat image archives, CLI logs and the writable overlay as private. Do not upload them as bug reports. Use temporary credentials for test services.
- The examples are ephemeral. Rebuild periodically with updated base images and review the software supply chain before adapting them to longer-lived use.
