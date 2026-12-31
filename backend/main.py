"""Entry point for the SUZARIS backend. The desktop shell starts this for you."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

import psutil
import uvicorn

from suzaris.config import data_dir, load_environment


def watch_parent(server: uvicorn.Server, parent: int) -> None:
    """Shut down if the desktop window is gone, so no process is left behind."""
    while psutil.pid_exists(parent):
        time.sleep(2)
    server.should_exit = True


def main() -> None:
    parser = argparse.ArgumentParser(description="SUZARIS backend")
    parser.add_argument("--port", type=int, default=int(os.environ.get("SUZARIS_PORT", "8765")))
    parser.add_argument("--parent", type=int, default=0, help="Exit when this process ends")
    parser.add_argument("--check", action="store_true", help="Check this computer and exit")
    options = parser.parse_args()
    load_environment()

    if options.check:
        from suzaris.doctor import run_checks

        sys.exit(run_checks())

    handlers: list[logging.Handler] = [
        RotatingFileHandler(data_dir() / "suzaris.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpcore", "faster_whisper", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    from suzaris.server import create_app

    config = uvicorn.Config(create_app(), host="127.0.0.1", port=options.port, log_config=None, access_log=False,
                            ws_max_size=2_000_000)
    server = uvicorn.Server(config)
    if options.parent:
        threading.Thread(target=watch_parent, args=(server, options.parent), daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
