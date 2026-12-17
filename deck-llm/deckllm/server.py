"""Start the rented GPU server on demand and stop it afterwards.

Provider-agnostic: config.yaml holds the shell commands, e.g. for RunPod
  start_cmd: runpodctl start pod <POD_ID>
  stop_cmd:  runpodctl stop pod <POD_ID>
Any provider CLI or API call (curl) works the same way."""

from __future__ import annotations

import shlex
import subprocess
import time
import urllib.error
import urllib.request


def is_ready(base_url: str, api_key: str | None = None, timeout: float = 5) -> bool:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    req = urllib.request.Request(base_url.rstrip("/") + "/models", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


class OnDemandServer:
    def __init__(self, cfg: dict, api_key: str | None = None, log=print):
        self.cfg, self.api_key, self.log = cfg, api_key, log
        self.started = False

    def _run(self, key: str):
        cmd = self.cfg.get(key)
        if cmd:
            self.log(f"[server] {key}: {cmd}")
            subprocess.run(shlex.split(cmd), check=True)

    def __enter__(self):
        url = self.cfg["base_url"]
        if is_ready(url, self.api_key):
            return self
        if not self.cfg.get("start_cmd"):
            raise RuntimeError(f"LLM server at {url} is not responding and no start_cmd is configured")
        self._run("start_cmd")
        self.started = True
        deadline = time.time() + self.cfg.get("ready_timeout_s", 600)
        while time.time() < deadline:  # model load can take minutes
            if is_ready(url, self.api_key):
                self.log("[server] ready")
                return self
            time.sleep(10)
        raise TimeoutError(f"LLM server at {url} not ready after {self.cfg.get('ready_timeout_s', 600)}s")

    def __exit__(self, *exc):
        # Only stop what we started, so a server someone else is using stays up.
        if self.started and self.cfg.get("stop_after", True):
            self._run("stop_cmd")
        return False
