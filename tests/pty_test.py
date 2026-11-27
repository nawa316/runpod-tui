#!/usr/bin/env python3
"""Drive runpod_tui.py through a pty against the mock server and validate requests."""
import fcntl
import os
import pty
import re
import select
import struct
import subprocess
import sys
import termios
import time

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "runpod_tui.py")
PORT = 18080
LOG = os.path.join(HERE, "requests.log")
ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Za-z0-9]")


def main():
    server = subprocess.Popen([sys.executable, os.path.join(HERE, "mock_server.py"), str(PORT), LOG],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    env = dict(os.environ)
    env.update({
        "TERM": "xterm-256color",
        "RUNPOD_API_KEY": "test-key",
        "RUNPOD_API_BASE": f"http://127.0.0.1:{PORT}/v2",
        "LANG": "C.UTF-8",
    })
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(sys.executable, [sys.executable, APP], env)

    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 110, 0, 0))

    output = b""

    def read_for(seconds):
        nonlocal output
        end = time.time() + seconds
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.1)
            if r:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    return
                if not data:
                    return
                output += data

    def send(keys, wait=1.0):
        os.write(fd, keys.encode())
        read_for(wait)

    read_for(4.0)
    send("j", 0.4)          # select second pod
    send("p", 0.5)          # pause -> confirm
    send("y", 2.0)          # confirm
    send("r", 2.0)          # refresh
    send("s", 2.0)          # start the exited pod
    send("x", 0.5)          # terminate -> confirm
    send("y", 2.0)
    send("q", 0.8)

    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass
    server.terminate()

    with open(LOG) as fh:
        requests = [line for line in fh if line.strip()]
    actions = [line for line in requests if '"/v2/pods/pod-2/action"' in line]
    print("requests:", len(requests))
    for line in requests:
        print("  ", line.strip())
    print("actions:", len(actions))
    text = ANSI.sub(b"", output).decode("utf-8", "replace")
    for needle in ("llama-train", "web-api", "45%", "pause", "start requested", "terminate"):
        print(f"screen contains {needle!r}: {needle.lower() in text.lower()}")
    if len(actions) != 3:
        print("FAIL: expected 3 actions on pod-2 (stop, start, terminate)")
        return 1
    if '"stop"' not in actions[0] or '"start"' not in actions[1] or '"terminate"' not in actions[2]:
        print("FAIL: wrong action order")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
