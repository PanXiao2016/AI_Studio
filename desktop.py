# -*- coding: utf-8 -*-
"""AI Studio 桌面入口：检测 8090，必要时后台拉起 FastAPI，再开独立窗口。

用 pythonw.exe 启动时没有控制台，uvicorn 必须传 log_config=None，
否则默认日志器访问 sys.stdout（None）会直接抛 AttributeError。
"""
import logging
import os
import socket
import sys
import threading
import time
import urllib.request

import uvicorn
import webview

HOST = "127.0.0.1"
PORT = 8090
URL = f"http://{HOST}:{PORT}"
HERE = os.path.dirname(os.path.abspath(__file__))

logging.basicConfig(
    filename=os.path.join(HERE, "desktop.log"),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("desktop")


def is_port_open(host, port, timeout=0.3):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex((host, port)) == 0


def start_backend():
    sys.path.insert(0, HERE)
    from app import app

    config = uvicorn.Config(app, host=HOST, port=PORT, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    try:
        server.run()
    except Exception:
        log.exception("backend crashed")


def wait_for_server(url, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.2)
    return False


def main():
    started_here = False
    if is_port_open(HOST, PORT):
        log.info("port %s already open, attach to running server", PORT)
    else:
        log.info("port %s closed, starting backend", PORT)
        threading.Thread(target=start_backend, daemon=True).start()
        started_here = True
        if not wait_for_server(URL):
            log.error("backend did not become ready in time")
            return 1
        log.info("backend ready")

    # frameless=False 保留标准 Windows 标题栏（可拖动/最小化）；
    # 若需完全无边框，改为 frameless=True，并自行实现拖动区域。
    webview.create_window(
        title="AI Studio — 2.5D 动画工作台",
        url=URL,
        width=1440,
        height=920,
        min_size=(1100, 720),
        background_color="#0f172a",
        text_select=True,
        frameless=False,
    )
    webview.start(private_mode=False)
    log.info("window closed (backend_started_here=%s)", started_here)
    return 0


if __name__ == "__main__":
    sys.exit(main())
