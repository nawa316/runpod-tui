#!/usr/bin/env python3
"""Small mock of Runpod API v2 used to test runpod-tui without a real key."""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

PODS = {
    "pod-1": {
        "id": "pod-1",
        "name": "llama-train",
        "status": "RUNNING",
        "actions": ["stop", "restart", "terminate"],
        "image": "runpod/pytorch:latest",
        "ports": ["22/tcp", "8888/http"],
        "gpu": {"id": "NVIDIA GeForce RTX 4090", "count": 1, "vcpuCount": 8, "memory": 32},
        "cloud": "SECURE",
        "cost": 0.69,
        "runtime": {
            "uptime": 7300,
            "cpu": {"util": 45},
            "memory": {"util": 60},
            "gpus": [{"util": 90, "memoryUtil": 70}],
            "ports": [{"private": 8888, "public": 41231, "ip": "1.2.3.4", "type": "http"}],
        },
        "ssh": {
            "proxy": {"host": "ssh.runpod.io", "port": 22, "username": "pod-1-token",
                      "command": "ssh pod-1-token@ssh.runpod.io -i ~/.ssh/id_ed25519"},
            "direct": {"host": "1.2.3.4", "port": 22022, "username": "root",
                       "command": "ssh root@1.2.3.4 -p 22022 -i ~/.ssh/id_ed25519"},
        },
    },
    "pod-2": {
        "id": "pod-2",
        "name": "web-api",
        "status": "RUNNING",
        "actions": ["stop", "restart", "terminate"],
        "image": "nginx:latest",
        "ports": ["22/tcp"],
        "cpu": {"id": "cpu5c", "vcpuCount": 4, "memory": 16},
        "cloud": "COMMUNITY",
        "cost": 0.08,
        "runtime": {
            "uptime": 300,
            "cpu": {"util": 12},
            "memory": {"util": 33},
            "gpus": [],
            "ports": [{"private": 22, "public": 40122, "ip": "5.6.7.8", "type": "tcp"}],
        },
        "ssh": {
            "proxy": {"host": "ssh.runpod.io", "port": 22, "username": "pod-2-token",
                      "command": "ssh pod-2-token@ssh.runpod.io -i ~/.ssh/id_ed25519"},
            "direct": None,
        },
    },
}

LOG = []
LOGFILE = None


def record(method, path, body):
    LOG.append((method, path, body))
    if LOGFILE:
        with open(LOGFILE, "a") as fh:
            fh.write(json.dumps([method, path, body]) + "\n")


def apply_action(pod_id, action):
    pod = PODS.get(pod_id)
    if not pod:
        return 404, {"error": "pod not found"}
    if action == "terminate":
        pod["status"] = "TERMINATED"
        pod["actions"] = []
    elif action == "stop":
        pod["status"] = "EXITED"
        pod["actions"] = ["start", "terminate"]
        pod["runtime"] = None
    elif action == "start":
        pod["status"] = "RUNNING"
        pod["actions"] = ["stop", "restart", "terminate"]
    return 200, pod


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        record("GET", self.path, None)
        if self.path.startswith("/v2/pods/"):
            pod_id = self.path.split("/v2/pods/")[1].split("?")[0]
            pod = PODS.get(pod_id)
            if pod:
                self.send_json(200, pod)
            else:
                self.send_json(404, {"error": "pod not found"})
        elif self.path.startswith("/v2/pods"):
            pods = [p for p in PODS.values() if p["status"] != "TERMINATED"]
            self.send_json(200, {"pods": pods, "pagination": {"hasNextPage": False}})
        elif self.path.startswith("/v2/billing/balance"):
            self.send_json(200, {"balanceAmount": 12.5, "billingMode": "PREPAID"})
        else:
            self.send_json(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        record("POST", self.path, body)
        if self.path.startswith("/v2/pods/") and self.path.endswith("/action"):
            pod_id = self.path.split("/v2/pods/")[1].split("/")[0]
            code, payload = apply_action(pod_id, body.get("action"))
            self.send_json(code, payload)
        else:
            self.send_json(404, {"error": "not found"})


def main():
    global LOGFILE
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18080
    LOGFILE = sys.argv[2] if len(sys.argv) > 2 else None
    if LOGFILE:
        open(LOGFILE, "w").close()
    server = HTTPServer(("127.0.0.1", port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
