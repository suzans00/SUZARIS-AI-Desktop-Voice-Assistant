"""CPU, memory, disk, network and battery readings from psutil."""

from __future__ import annotations

import os
import platform
import time
from pathlib import Path

import psutil


class SystemMonitor:
    def __init__(self) -> None:
        psutil.cpu_percent(None)  # The first call only sets a baseline.
        self._net = (time.monotonic(), psutil.net_io_counters())

    def snapshot(self) -> dict:
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(Path.home().anchor or "/")
        now, counters = time.monotonic(), psutil.net_io_counters()
        then, before = self._net
        self._net = (now, counters)
        elapsed = max(now - then, 0.001)
        return {
            "cpu": psutil.cpu_percent(None),
            "ram": memory.percent,
            "ram_used": memory.total - memory.available,
            "ram_total": memory.total,
            "disk": disk.percent,
            "disk_free": disk.free,
            "disk_total": disk.total,
            "down": max(0, counters.bytes_recv - before.bytes_recv) / elapsed if counters and before else 0,
            "up": max(0, counters.bytes_sent - before.bytes_sent) / elapsed if counters and before else 0,
            "battery": self.battery(),
        }

    @staticmethod
    def battery() -> dict | None:
        reader = getattr(psutil, "sensors_battery", None)
        reading = reader() if reader else None
        if reading is None:
            return None
        minutes = reading.secsleft // 60 if reading.secsleft and reading.secsleft > 0 else None
        return {"percent": round(reading.percent), "charging": bool(reading.power_plugged), "minutes_left": minutes}

    @staticmethod
    def details() -> dict:
        return {
            "computer": platform.node(),
            "system": f"{platform.system()} {platform.release()}",
            "processor": platform.processor() or platform.machine(),
            "cores": psutil.cpu_count(logical=False) or os.cpu_count(),
            "threads": os.cpu_count(),
            "boot_time": psutil.boot_time(),
        }

    @staticmethod
    def top_processes(limit: int = 6) -> list[dict]:
        totals: dict[str, int] = {}
        for process in psutil.process_iter(["name", "memory_info"]):
            info = process.info
            if info["name"] and info["memory_info"]:
                totals[info["name"]] = totals.get(info["name"], 0) + info["memory_info"].rss
        ranked = sorted(totals.items(), key=lambda item: -item[1])[:limit]
        return [{"name": name, "memory": memory} for name, memory in ranked]
