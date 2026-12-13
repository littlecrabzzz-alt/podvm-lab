"""Use the stock SDK to test two live instances through the forwarded endpoints."""
import asyncio
from contextlib import AsyncExitStack
from datetime import timedelta
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
from opensandbox import Sandbox
from opensandbox.config import ConnectionConfig


APP = r"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/events":
            return super().do_GET()
        marker = Path("marker").read_text()
        with urlopen("http://10.0.2.2:19090/" + marker, timeout=8) as reply:
            reply.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for value in (marker, "done"):
            self.wfile.write(("data: " + value + "\n\n").encode())
            self.wfile.flush()

import os
os.chdir("/tmp")
ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
"""


class Callback(BaseHTTPRequestHandler):
    seen = set()

    def do_GET(self):
        if self.path not in ("/a", "/b"):
            self.send_error(404)
            return
        self.seen.add(self.path[1:])
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


async def verify_http(box, marker):
    endpoint = await box.get_endpoint(8080)
    url = "http://" + endpoint.endpoint.rstrip("/") + "/marker"
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        for _ in range(60):
            try:
                response = await client.get(url, headers=endpoint.headers)
                if response.status_code == 200:
                    if response.text != marker:
                        raise RuntimeError("unexpected sandbox marker")
                    break
            except httpx.TransportError:
                pass
            await asyncio.sleep(1)
        else:
            raise RuntimeError("service did not become ready within the retry budget")
        async with client.stream("GET", url.rsplit("/", 1)[0] + "/events",
                                 headers=endpoint.headers) as stream:
            stream.raise_for_status()
            lines = [line async for line in stream.aiter_lines() if line]
            if lines != ["data: " + marker, "data: done"] or marker not in Callback.seen:
                raise RuntimeError("SSE or guest callback check failed")


async def main():
    key = sys.stdin.readline().strip()
    if not key:
        raise RuntimeError("supply the local sandbox server key on stdin")
    async with AsyncExitStack() as cleanup:
        boxes = {}
        for marker in ("a", "b"):
            print("Creating", marker, file=sys.stderr)
            box = await Sandbox.create(
                image="python:3.11-slim",
                entrypoint=["python", "-u", "-c", APP],
                timeout=timedelta(minutes=20),
                ready_timeout=timedelta(seconds=180),
                resource={"cpu": "1", "memory": "384Mi"},
                connection_config=ConnectionConfig(
                    domain="127.0.0.1:18090", api_key=key,
                    request_timeout=timedelta(seconds=240)
                ),
            )
            boxes[marker] = box
            cleanup.push_async_callback(box.close)

            async def remove(name=marker):
                if name in boxes:
                    await boxes[name].kill()

            cleanup.push_async_callback(remove)
            await box.files.write_file("/tmp/marker", marker)
            if await box.files.read_file("/tmp/marker") != marker:
                raise RuntimeError("file read-back failed")
            await verify_http(box, marker)
            print("File and endpoint OK", marker, file=sys.stderr)
        await verify_http(boxes["a"], "a")
        await boxes["b"].renew(timedelta(minutes=15))
        await boxes["a"].kill()
        del boxes["a"]
        await verify_http(boxes["b"], "b")
    print(json.dumps({"sdk": "1.2.0", "ok": True, "instances": 2,
                      "files": True, "http": True, "renew": True, "delete": True,
                      "sse": True, "callbacks": sorted(Callback.seen)}))


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 19090), Callback) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            asyncio.run(main())
        finally:
            server.shutdown()
