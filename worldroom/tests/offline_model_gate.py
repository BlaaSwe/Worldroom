"""Verify an existing Ollama container with Docker network=none using only a local stdio relay."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
import threading


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--container",
        required=True,
        help="Existing network-isolated container containing Python 3 and a running local Ollama on port 11434",
    )
    p.add_argument("--model", required=True)
    p.add_argument("--switch-model")
    p.add_argument("--operation", choices=["text", "vision", "embeddings", "tools", "cancel"], default="text")
    p.add_argument("--tokens", type=int, default=128)
    p.add_argument("--receipt", type=Path, required=True)
    p.add_argument("--stage-observation", action="store_true")
    p.add_argument("--single-tool-fixture", action="store_true")
    args = p.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.container):
        p.error("Invalid container name")

    def docker(*cmd):
        return subprocess.check_output(["docker", *cmd], text=True, timeout=12).strip()

    if docker("inspect", args.container, "--format", "{{.HostConfig.NetworkMode}}") != "none":
        p.error("Gate requires Docker network mode none")

    def inside(command):
        return docker("exec", args.container, "python", "-c", command)

    interfaces = json.loads(inside("import json,os;print(json.dumps(sorted(os.listdir('/sys/class/net'))))"))
    outside = int(inside("import socket;print(socket.socket().connect_ex(('1.1.1.1',443)))"))
    if interfaces != ["lo"] or outside == 0:
        p.error("Container network isolation check failed")
    runtime = json.loads(
        inside(
            "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:11434/api/version',timeout=4).read().decode())"
        )
    )["version"]
    relay = (
        "import http.client,sys\n"
        "c=http.client.HTTPConnection('127.0.0.1',11434,timeout=140)\n"
        "c.request(sys.argv[1],sys.argv[2],body=sys.stdin.buffer.read() or None,headers={'Content-Type':'application/json'})\n"
        "r=c.getresponse();print(r.status,flush=True)\n"
        "while line:=r.readline():\n sys.stdout.buffer.write(line);sys.stdout.buffer.flush()\n"
    )

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def forward(self):
            if self.path not in {"/api/tags", "/api/chat", "/api/show", "/api/embed"}:
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= 2_000_000:
                self.send_error(413)
                return
            cmd = ["docker", "exec", "-i", args.container, "python", "-c", relay, self.command, self.path]
            with subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            ) as child:
                try:
                    child.stdin.write(self.rfile.read(length))
                    child.stdin.close()
                    self.send_response(int(child.stdout.readline()))
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    for line in child.stdout:
                        self.wfile.write(line)
                        self.wfile.flush()
                except (ConnectionError, OSError):
                    pass
                finally:
                    if child.poll() is None:
                        child.terminate()

        do_GET = do_POST = forward

    with ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as proxy:
        thread = threading.Thread(target=proxy.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{proxy.server_port}"
            cmd = [
                sys.executable,
                str(Path(__file__).with_name("live_provider.py")),
                "--provider",
                "ollama",
                "--model",
                args.model,
                "--endpoint",
                url,
                "--operation",
                args.operation,
                "--tokens",
                str(args.tokens),
            ]
            if args.switch_model:
                cmd.extend(("--switch-model", args.switch_model, "--switch-endpoint", url))
            if args.stage_observation:
                cmd.append("--stage-observation")
            if args.single_tool_fixture:
                cmd.append("--single-tool-fixture")
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=280)
            evidence = json.loads(result.stdout)
            evidence.update(
                networkMode="none",
                interfaces=interfaces,
                outsideConnectErrno=outside,
                runtime="Ollama " + runtime,
                transport="Local streaming HTTP relayed through docker exec to isolated runtime.",
            )
            args.receipt.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
            print(evidence["status"], args.receipt)
            return result.returncode
        finally:
            proxy.shutdown()
            thread.join(4)


if __name__ == "__main__":
    raise SystemExit(main())
