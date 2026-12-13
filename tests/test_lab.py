import argparse
from functools import partial
import unittest
from unittest.mock import patch

from runtime import podvm


class PortTests(unittest.TestCase):
    def test_example_ports(self):
        ports = podvm.parse_ports("18090,40100-40200")
        self.assertEqual(len(ports), 102)
        self.assertEqual(ports[0], 18090)
        self.assertEqual(ports[-1], 40200)

    def test_rejects_unsafe_specs(self):
        for spec in ("", "8080,8080", "70000", "22", "9000-8000",
                     "40000-50000", "18080,\n", "1234,hostfwd=tcp::1234-:1234"):
            with self.subTest(spec=spec), self.assertRaises(podvm.Failure):
                podvm.parse_ports(spec)

    def test_forwarding_is_loopback_only(self):
        for arch in ("aarch64", "x86_64"):
            args = podvm.qemu_command(arch, 1024, 2, [18081, 18082])
            net = args[args.index("-netdev") + 1]
            self.assertIn("hostfwd=unix:/tmp/podvm/docker.sock-:2376", net)
            self.assertEqual(net.count("hostfwd=tcp:127.0.0.1:"), 2)
            self.assertNotIn("hostfwd=tcp::", net)
            self.assertIn("accel=tcg", args[args.index("-machine") + 1])


class PairTests(unittest.TestCase):
    def setUp(self):
        self.args = argparse.Namespace(image="sample:v2", image_b="sample:v1", port=8080,
                                       env_file=None, path="/ready", timeout=10, keep=False,
                                       command=[])

    @patch.object(podvm, "docker")
    @patch.object(podvm, "await_pair", return_value=[200, 204])
    def test_does_not_replace_default_command(self, check, docker):
        docker.side_effect = ["first-id", "second-id", ""]
        result = podvm.pair(self.args)
        self.assertEqual(docker.call_args_list[0].args[-1], "sample:v2")
        self.assertEqual(docker.call_args_list[1].args[-1], "sample:v1")
        docker.assert_called_with("rm", "-f", "first-id", "second-id", timeout=10)
        self.assertEqual(result["http"], [200, 204])

    @patch.object(podvm, "docker")
    def test_cleanup_after_partial_creation(self, docker):
        docker.side_effect = ["owned-id", podvm.Failure("name collision"), ""]
        with self.assertRaises(podvm.Failure):
            podvm.pair(self.args)
        docker.assert_called_with("rm", "-f", "owned-id", timeout=10)

    @patch.object(podvm, "docker")
    def test_invalid_image_never_runs(self, docker):
        self.args.image_b = "--privileged"
        with self.assertRaises(podvm.Failure):
            podvm.pair(self.args)
        docker.assert_not_called()

    @patch.object(podvm, "request", return_value=(200, b"a"))
    def test_detects_cross_wired_endpoints(self, _):
        with self.assertRaises(podvm.Failure):
            podvm.await_pair([18081, 18082], "/", 1, True)

    def test_callbacks_use_a_fresh_path(self):
        with podvm.callbacks() as (base, seen):
            prefix = "/" + base.rsplit("/", 1)[-1]
            get = partial(podvm.request, podvm.CALLBACK)
            self.assertEqual(get("/invalid/a")[0], 404)
            self.assertFalse(seen)
            self.assertEqual(get(prefix + "/b")[0], 200)
            self.assertEqual(seen, {"b"})

    @patch.object(podvm, "request", side_effect=[(0, b""), (200, b"b")])
    @patch.object(podvm, "await_pair", return_value=[200, 200])
    @patch.object(podvm, "docker")
    def test_smoke_forwards_timeout_to_every_guest_operation(self, docker, check, request):
        def simulate(*args, timeout):
            self.assertEqual(timeout, 247)
            if args[0] == "run":
                url = next(arg for arg in args if arg.startswith("CALLBACK="))
                path = "/" + url.split("/")[-1] + "/" + args[4][-1]
                conn = podvm.http.client.HTTPConnection("127.0.0.1", podvm.CALLBACK)
                conn.request("GET", path)
                self.assertEqual(conn.getresponse().status, 200)
                conn.close()
            if args[0] == "exec":
                label = args[1][-1]
                return f"net:[{ord(label)}]\n{label}"
            return ""
        docker.side_effect = simulate
        self.assertTrue(podvm.smoke(247)["deleted_a_b_alive"])
        self.assertEqual(docker.call_count, 5)


if __name__ == "__main__":
    unittest.main()
