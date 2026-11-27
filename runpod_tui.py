#!/usr/bin/env python3
"""runpod-tui - a small curses TUI to manage Runpod pods.

Features:
  - list pods with status, spec, cost, uptime and live CPU/MEM/GPU utilization
  - start (resume), pause (stop, keeps disk), restart, terminate
  - auto-refresh, confirmation on destructive actions, API error banner

Config:
  ~/.config/runpod-tui/config.json  {"api_key": "...", "refresh": 10, "base": "..."}
  Environment overrides: RUNPOD_API_KEY, RUNPOD_API_BASE, RUNPOD_REFRESH
"""

import argparse
import curses
import getpass
import json
import os
import queue
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_BASE = "https://api.runpod.io/v2"
CONFIG_DIR = Path.home() / ".config" / "runpod-tui"
CONFIG_FILE = CONFIG_DIR / "config.json"

STATUS_MAP = {
    "RUNNING": ("running", 2),
    "EXITED": ("exited", 3),
    "PROVISIONING": ("provision", 4),
    "STARTING": ("starting", 4),
    "ERROR": ("error", 1),
    "TERMINATED": ("terminated", 1),
}

ACTION_LABEL = {"start": "start", "stop": "pause", "restart": "restart", "terminate": "terminate"}


# --------------------------------------------------------------------------- api


class ApiError(Exception):
    def __init__(self, message, status=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class Api:
    def __init__(self, key, base=DEFAULT_BASE):
        self.key = key
        self.base = base.rstrip("/")

    def _request(self, method, path, body=None, timeout=25):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={
                "Authorization": "Bearer " + self.key,
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "runpod-tui/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as resp:
                raw = resp.read()
                return json.loads(raw.decode()) if raw else {}
        except urllib.error.HTTPError as exc:
            message = ""
            try:
                raw = exc.read().decode()
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    message = parsed.get("error") or parsed.get("message") or raw[:200]
                else:
                    message = str(parsed)[:200]
            except Exception:
                message = str(exc.reason)
            raise ApiError(
                f"HTTP {exc.code}: {message}" if message else f"HTTP {exc.code}",
                status=exc.code,
                retry_after=exc.headers.get("Retry-After") if exc.headers else None,
            )
        except urllib.error.URLError as exc:
            raise ApiError(f"network error: {exc.reason}")
        except json.JSONDecodeError:
            raise ApiError("invalid JSON from API")

    def list_pods(self):
        pods, cursor, pages = [], None, 0
        while pages < 10:
            path = "/pods?limit=200"
            if cursor:
                path += "&cursor=" + urllib.parse.quote(cursor)
            data = self._request("GET", path)
            pods.extend(data.get("pods") or [])
            pagination = data.get("pagination") or {}
            cursor = pagination.get("nextCursor")
            if not pagination.get("hasNextPage") or not cursor:
                break
            pages += 1
        return pods

    def get_pod(self, pod_id):
        return self._request("GET", "/pods/" + urllib.parse.quote(pod_id))

    def action(self, pod_id, action):
        return self._request(
            "POST", "/pods/" + urllib.parse.quote(pod_id) + "/action", {"action": action}
        )

    def balance(self):
        return self._request("GET", "/billing/balance")


# ------------------------------------------------------------------------ config


def load_config():
    cfg = {"api_key": os.environ.get("RUNPOD_API_KEY", ""), "refresh": 10, "base": DEFAULT_BASE}
    if CONFIG_FILE.exists():
        try:
            stored = json.loads(CONFIG_FILE.read_text())
            cfg.update({k: v for k, v in stored.items() if v is not None})
        except (ValueError, OSError):
            pass
    if os.environ.get("RUNPOD_API_BASE"):
        cfg["base"] = os.environ["RUNPOD_API_BASE"]
    if os.environ.get("RUNPOD_REFRESH"):
        cfg["refresh"] = int(os.environ["RUNPOD_REFRESH"])
    return cfg


def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2) + "\n")
    try:
        os.chmod(CONFIG_FILE, 0o600)
        os.chmod(CONFIG_DIR, 0o700)
    except OSError:
        pass


def ask_api_key():
    print("Runpod API key (input hidden, https://www.runpod.io/console/user/settings):")
    key = getpass.getpass("> ").strip()
    return key


# --------------------------------------------------------------------- utilities


def fmt_uptime(seconds):
    if not seconds:
        return "-"
    seconds = int(seconds)
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, _ = divmod(seconds, 60)
    if days:
        return f"{days}d{hours}h"
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m"


def pod_spec(pod):
    gpu = pod.get("gpu")
    if gpu:
        count = gpu.get("count") or 1
        name = str(gpu.get("id") or "GPU").replace("NVIDIA ", "")
        return f"{name} x{count}" if count > 1 else name
    cpu = pod.get("cpu")
    if cpu:
        return f"{cpu.get('vcpuCount', '?')} vCPU / {cpu.get('memory', '?')} GB"
    return "-"


def pod_metrics(detail):
    runtime = (detail or {}).get("runtime") or {}
    cpu = (runtime.get("cpu") or {}).get("util")
    mem = (runtime.get("memory") or {}).get("util")
    gpus = runtime.get("gpus") or []
    gpu = max((g.get("util") or 0 for g in gpus), default=None) if gpus else None
    return cpu, mem, gpu


def pct(value):
    return "  -  " if value is None else f"{int(value):3d}%"


def clip(text, width):
    text = str(text)
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return text[: width - 1] + "~"


def ssh_command(pod):
    ssh = (pod or {}).get("ssh") or {}
    direct = ssh.get("direct")
    if direct and direct.get("command"):
        return direct["command"]
    proxy = ssh.get("proxy")
    if proxy and proxy.get("command"):
        return proxy["command"]
    return ""


# --------------------------------------------------------------------------- tui


class App:
    def __init__(self, screen, api, cfg):
        self.screen = screen
        self.api = api
        self.cfg = cfg
        self.refresh_interval = max(3, int(cfg.get("refresh") or 10))
        self.auto = True
        self.pods = []
        self.details = {}
        self.balance = None
        self.selected = 0
        self.offset = 0
        self.busy = False
        self.message = ""
        self.message_kind = "info"
        self.last_update = 0.0
        self.last_error = ""
        self.commands = queue.Queue()
        self.results = queue.Queue()
        self.stop_worker = False
        self.worker = threading.Thread(target=self._worker_loop, daemon=True)
        self.worker.start()
        self.refresh()

    # -- worker ------------------------------------------------------------

    def refresh(self):
        if not self.busy:
            self.busy = True
            self.commands.put(("refresh", None))

    def run_action(self, action):
        pod = self.current_pod()
        if not pod:
            return
        self.busy = True
        self.message = f"{ACTION_LABEL.get(action, action)}: {pod.get('name')}..."
        self.message_kind = "info"
        self.commands.put(("action", (pod.get("id"), action, pod.get("name"))))

    def _worker_loop(self):
        while not self.stop_worker:
            try:
                kind, payload = self.commands.get(timeout=0.3)
            except queue.Empty:
                continue
            if kind == "refresh":
                self._do_refresh()
            elif kind == "action":
                pod_id, action, name = payload
                try:
                    self.api.action(pod_id, action)
                    self.results.put(("info", f"{ACTION_LABEL.get(action, action)} requested for {name}"))
                    self._do_refresh()
                except ApiError as exc:
                    self.results.put(("error", f"{ACTION_LABEL.get(action, action)} failed: {exc}"))
                except Exception as exc:  # pragma: no cover
                    self.results.put(("error", f"{ACTION_LABEL.get(action, action)} failed: {exc}"))
            elif kind == "quit":
                break

    def _do_refresh(self):
        try:
            pods = self.api.list_pods()
        except ApiError as exc:
            self.results.put(("error", str(exc)))
            self.results.put(("data", (None, None, None)))
            return
        details = {}
        for pod in pods:
            if pod.get("status") == "RUNNING":
                try:
                    details[pod.get("id")] = self.api.get_pod(pod.get("id"))
                except ApiError:
                    pass
        balance = None
        try:
            balance = self.api.balance().get("balanceAmount")
        except (ApiError, AttributeError):
            pass
        self.results.put(("data", (pods, details, balance)))

    # -- data handling -----------------------------------------------------

    def handle_results(self):
        while True:
            try:
                kind, payload = self.results.get_nowait()
            except queue.Empty:
                return
            if kind == "data":
                pods, details, balance = payload
                if pods is not None:
                    current_id = None
                    if self.pods and 0 <= self.selected < len(self.pods):
                        current_id = self.pods[self.selected].get("id")
                    self.pods = pods
                    self.details = details or {}
                    self.balance = balance
                    self.last_update = time.time()
                    self.last_error = ""
                    if current_id:
                        for index, pod in enumerate(pods):
                            if pod.get("id") == current_id:
                                self.selected = index
                                break
                    self.selected = max(0, min(self.selected, len(pods) - 1))
                self.busy = False
            elif kind in ("info", "error"):
                self.message = payload
                self.message_kind = kind
                if kind == "error":
                    self.last_error = payload
                self.busy = False if not self.commands.qsize() else self.busy

    def current_pod(self):
        if 0 <= self.selected < len(self.pods):
            return self.pods[self.selected]
        return None

    def current_detail(self):
        pod = self.current_pod()
        if pod:
            return self.details.get(pod.get("id"))
        return None

    # -- drawing -----------------------------------------------------------

    def add(self, y, x, text, attr=0):
        height, width = self.screen.getmaxyx()
        if y < 0 or y >= height or x >= width:
            return
        text = clip(text, width - x)
        if not text:
            return
        try:
            self.screen.addstr(y, x, text, attr)
        except curses.error:
            pass

    def draw(self):
        self.screen.erase()
        height, width = self.screen.getmaxyx()
        self.init_colors()
        top_attr = curses.color_pair(6) | curses.A_BOLD
        dim = 0

        pods = self.pods
        running = sum(1 for p in pods if p.get("status") == "RUNNING")
        spend = sum((p.get("cost") or 0) for p in pods if p.get("status") == "RUNNING")
        balance = f"${self.balance:.2f}" if isinstance(self.balance, (int, float)) else "?"
        auto = f"auto {self.refresh_interval}s" if self.auto else "auto off"
        stamp = time.strftime("%H:%M:%S", time.localtime(self.last_update)) if self.last_update else "--:--:--"
        self.add(0, 0, " runpod-tui ", top_attr)
        self.add(0, 12, f"bal {balance}   pods {len(pods)} (run {running})   ${spend:.2f}/h   {auto}   upd {stamp}", top_attr)
        self.add(0, max(0, width - 10), "[q]uit", dim)

        if self.last_error:
            status_attr = curses.color_pair(1)
            self.add(1, 0, " ! " + self.last_error, status_attr)
        else:
            self.add(1, 0, " " + (self.message or "ready"), curses.color_pair(4) if self.busy else dim)

        cols = self.column_layout(width)
        header_y = 2
        x = 0
        for label, col_width, _ in cols:
            self.add(header_y, x, clip(label.ljust(col_width), col_width), curses.A_UNDERLINE)
            x += col_width + 2
        self.add(header_y, max(0, width - len("q quit  r refresh  a auto") - 1), "q quit r refresh a auto", dim)

        table_top = header_y + 1
        details_height = 5 if height >= 20 else 0
        footer_height = 2
        rows_visible = max(1, height - table_top - details_height - footer_height - 1)

        if self.selected < self.offset:
            self.offset = self.selected
        if self.selected >= self.offset + rows_visible:
            self.offset = self.selected - rows_visible + 1
        self.offset = max(0, min(self.offset, max(0, len(pods) - rows_visible)))

        if not pods:
            self.add(table_top + 1, 2, "No pods found.", dim)
        for row_index, pod in enumerate(pods[self.offset : self.offset + rows_visible]):
            line = table_top + row_index
            selected = (self.offset + row_index) == self.selected
            row_attr = 0
            detail = self.details.get(pod.get("id")) if pod.get("status") == "RUNNING" else None
            cpu, mem, gpu = pod_metrics(detail)
            status = pod.get("status") or "?"
            status_text, color = STATUS_MAP.get(status, (status.lower(), 7))
            values = {
                "NAME": clip(pod.get("name") or pod.get("id") or "?", 22),
                "STATUS": status_text,
                "SPEC": clip(pod_spec(pod), 24),
                "CPU": pct(cpu),
                "MEM": pct(mem),
                "GPU": pct(gpu),
                "COST": f"${(pod.get('cost') or 0):.2f}",
                "UP": fmt_uptime(((detail or {}).get("runtime") or {}).get("uptime") if detail else None),
            }
            x = 0
            for label, col_width, key in cols:
                attr = row_attr
                if key == "STATUS":
                    attr = curses.color_pair(color) | curses.A_BOLD
                if selected:
                    attr |= curses.A_REVERSE
                self.add(line, x, clip(values[key].ljust(col_width), col_width), attr)
                x += col_width + 2

        if details_height:
            self.draw_details(height - details_height - footer_height, width)

        footer_y = height - 2
        keys = " s start   p pause   R restart   x terminate   r refresh   a auto-refresh   j/k move   q quit"
        self.add(footer_y, 0, clip(keys, width), curses.color_pair(6))
        self.add(footer_y + 1, 0, "", 0)
        self.screen.refresh()

    def column_layout(self, width):
        full = [
            ("NAME", 20, "NAME"),
            ("STATUS", 10, "STATUS"),
            ("SPEC", 22, "SPEC"),
            ("CPU", 5, "CPU"),
            ("MEM", 5, "MEM"),
            ("GPU", 5, "GPU"),
            ("$/HR", 6, "COST"),
            ("UP", 7, "UP"),
        ]
        included = {"NAME", "STATUS", "CPU", "MEM"}
        optional = ["SPEC", "GPU", "COST", "UP"]
        def total():
            cols = [c for c in full if c[2] in included]
            return sum(c[1] for c in cols) + 2 * (len(cols) - 1)
        for key in optional:
            included.add(key)
            if total() > width - 1:
                included.discard(key)
        return [c for c in full if c[2] in included]

    def draw_details(self, y, width):
        pod = self.current_pod()
        detail = self.current_detail()
        self.add(y, 0, "-" * width, curses.color_pair(7))
        if not pod:
            return
        runtime = ((detail or {}).get("runtime") or {})
        gpus = runtime.get("gpus") or []
        gpu_extra = ""
        if gpus:
            parts = []
            for index, gpu in enumerate(gpus[:2]):
                parts.append(f"g{index} {gpu.get('util', 0)}%/{gpu.get('memoryUtil', 0)}%")
            gpu_extra = "  VRAM " + " ".join(parts)
        self.add(y + 1, 0, f" {pod.get('name')}  [{pod.get('id')}]  {pod.get('status')}  {pod_spec(pod)}  ${(pod.get('cost') or 0):.2f}/h")
        image = clip(pod.get("image") or "-", max(10, width - 10))
        self.add(y + 2, 0, f" image: {image}{gpu_extra}", curses.color_pair(7))
        command = ssh_command(detail or pod)
        self.add(y + 3, 0, " ssh:   " + clip(command or "no ssh mapping (start the pod with SSH, 22/tcp published)", width - 8))
        ports = runtime.get("ports") or []
        if ports:
            text = " ".join(
                f"{p.get('private')}->{p.get('ip') or '?'}:{p.get('public') or '?'}"
                for p in ports[:4]
            )
        else:
            text = " ".join(str(p) for p in (pod.get("ports") or [])[:6]) or "-"
        self.add(y + 4, 0, " ports: " + clip(text, width - 8), curses.color_pair(7))

    def init_colors(self):
        if hasattr(self, "has_color"):
            return
        self.has_color = False
        if not curses.has_colors():
            return
        try:
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_RED, -1)
            curses.init_pair(2, curses.COLOR_GREEN, -1)
            curses.init_pair(3, curses.COLOR_YELLOW, -1)
            curses.init_pair(4, curses.COLOR_CYAN, -1)
            curses.init_pair(6, curses.COLOR_CYAN, -1)
            curses.init_pair(7, curses.COLOR_WHITE, -1)
            curses.init_pair(8, curses.COLOR_BLACK, curses.COLOR_CYAN)
            self.has_color = True
        except curses.error:
            pass

    # -- interaction -------------------------------------------------------

    def confirm(self, title, lines):
        height, width = self.screen.getmaxyx()
        box_width = min(width - 4, 64)
        box_height = len(lines) + 4
        top = max(1, (height - box_height) // 2)
        left = max(1, (width - box_width) // 2)
        for i in range(box_height):
            self.add(top + i, left, " " * box_width, curses.color_pair(1) | curses.A_REVERSE)
        self.add(top, left, " " + clip(title, box_width - 2), curses.color_pair(1) | curses.A_REVERSE | curses.A_BOLD)
        for index, line in enumerate(lines):
            self.add(top + 1 + index, left + 1, clip(line, box_width - 2), curses.color_pair(1) | curses.A_REVERSE)
        self.add(top + box_height - 1, left + 1, "y = yes   any other key = cancel", curses.color_pair(1) | curses.A_REVERSE | curses.A_BOLD)
        self.screen.refresh()
        while True:
            key = self.screen.getch()
            if key in (ord("y"), ord("Y")):
                return True
            if key != -1:
                return False

    def handle_key(self, key):
        pod = self.current_pod()
        if key in (ord("q"), 27):
            return False
        if key in (curses.KEY_DOWN, ord("j")) and self.pods:
            self.selected = min(len(self.pods) - 1, self.selected + 1)
        elif key in (curses.KEY_UP, ord("k")) and self.pods:
            self.selected = max(0, self.selected - 1)
        elif key == ord("g") and self.pods:
            self.selected = 0
        elif key == ord("G") and self.pods:
            self.selected = len(self.pods) - 1
        elif key == ord("r"):
            self.refresh()
        elif key == ord("a"):
            self.auto = not self.auto
            self.message = "auto-refresh " + ("on" if self.auto else "off")
        elif pod and not self.busy:
            actions = pod.get("actions") or []
            if key == ord("s") and "start" in actions:
                self.run_action("start")
            elif key == ord("p") and "stop" in actions:
                name = pod.get("name")
                if self.confirm(
                    f"Pause {name}?",
                    [
                        "The pod stops and compute is released; its disk/volume stays.",
                        "You can start it again later.",
                    ],
                ):
                    self.run_action("stop")
            elif key == ord("R") and "restart" in actions:
                if self.confirm(f"Restart {pod.get('name')}?", ["The container will be restarted."]):
                    self.run_action("restart")
            elif key == ord("x") and "terminate" in actions:
                name = pod.get("name")
                if self.confirm(
                    f"TERMINATE {name}? This is irreversible!",
                    [
                        "Pod is deleted and compute released.",
                        "Host-local persistent storage attached to it is destroyed.",
                    ],
                ):
                    self.run_action("terminate")
        return True

    def loop(self):
        curses.curs_set(0)
        self.screen.nodelay(True)
        self.screen.keypad(True)
        curses.set_escdelay(25) if hasattr(curses, "set_escdelay") else None
        running = True
        while running:
            self.handle_results()
            if self.auto and not self.busy and self.last_update and (time.time() - self.last_update) >= self.refresh_interval:
                self.refresh()
            self.draw()
            deadline = time.time() + 0.2
            while time.time() < deadline:
                key = self.screen.getch()
                if key == -1:
                    time.sleep(0.03)
                    continue
                if key == curses.KEY_RESIZE:
                    self.screen.clear()
                    break
                running = self.handle_key(key)
                if not running:
                    break
        self.stop_worker = True


# -------------------------------------------------------------------------- main


def main(argv=None):
    parser = argparse.ArgumentParser(description="Runpod pod manager TUI")
    parser.add_argument("--setup", action="store_true", help="set/replace the API key and exit")
    parser.add_argument("--refresh", type=int, help="auto refresh interval in seconds")
    parser.add_argument("--base", help="API base URL (default https://api.runpod.io/v2)")
    args = parser.parse_args(argv)

    cfg = load_config()
    if args.base:
        cfg["base"] = args.base
    if args.refresh:
        cfg["refresh"] = args.refresh

    if args.setup:
        key = ask_api_key()
        if not key:
            print("No key entered, nothing saved.")
            return 1
        cfg["api_key"] = key
        save_config(cfg)
        print(f"Saved to {CONFIG_FILE}")
        return 0

    if not cfg.get("api_key"):
        key = ask_api_key()
        if not key:
            print("API key is required.")
            return 1
        cfg["api_key"] = key
        save_config(cfg)

    api = Api(cfg["api_key"], cfg.get("base") or DEFAULT_BASE)
    try:
        curses.wrapper(lambda screen: App(screen, api, cfg).loop())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ApiError as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
