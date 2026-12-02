"""Background RSS sampler for the worker process and the llama-server on the VLM port.

Notes on what is measured (see README): RSS of llama-server includes the mmap'd
model weights resident in memory; macOS `footprint` reports a much smaller
phys_footprint for the same process. We record RSS (sampled) for both processes
and label it as such; we never mix the two.
"""

from __future__ import annotations

import os
import threading
from typing import Self

import psutil


def find_llama_pid(port: int) -> int | None:
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            cmd = p.info["cmdline"] or []
            if (
                cmd
                and "llama-server" in cmd[0]
                and "--port" in cmd
                and cmd[cmd.index("--port") + 1] == str(port)
            ):
                return p.pid
        except (psutil.Error, IndexError, ValueError):
            continue
    return None


class MemWatch:
    def __init__(self, vlm_port: int = 8090, interval: float = 0.2):
        self.interval = interval
        self.self_proc = psutil.Process(os.getpid())
        self.vlm_port = vlm_port
        self._stop = threading.Event()
        self._vlm_pid: int | None = None
        self.reset()

    def reset(self) -> None:
        self.peak_worker = 0.0
        self.peak_vlm = 0.0

    def _sample(self) -> None:
        mb = 1024 * 1024
        try:
            self.peak_worker = max(
                self.peak_worker, self.self_proc.memory_info().rss / mb
            )
        except psutil.Error:
            pass
        if self._vlm_pid is None or not psutil.pid_exists(self._vlm_pid):
            self._vlm_pid = find_llama_pid(self.vlm_port)
        pid = self._vlm_pid
        if pid:
            try:
                self.peak_vlm = max(
                    self.peak_vlm, psutil.Process(pid).memory_info().rss / mb
                )
            except psutil.Error:
                pass

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            self._sample()

    def __enter__(self) -> Self:
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._t.join(timeout=2)

    def snapshot(self) -> dict:
        self._sample()
        return {
            "worker_rss_mb": round(self.peak_worker, 1),
            "vlm_rss_mb": round(self.peak_vlm, 1),
        }
