# -*- coding: utf-8 -*-
"""AI Studio 桌面入口：识别/拉起 8090 后端，再开 PyWebView 原生独立窗口。

设计要点
--------
1. 服务识别不能只看端口通不通。8090 可能是别的程序占着，直接开窗口只会得到
   一个连不上的空白页。因此用项目自带的 /api/status 做身份校验：只有返回
   AI Studio 的状态结构才认为"是本项目的后端"。
2. 用 pythonw.exe 启动时没有控制台，uvicorn 必须传 log_config=None，否则默认
   日志器访问 sys.stdout（None）会直接抛 AttributeError。
3. 后端跑在守护线程里，主线程只跑窗口。窗口关闭 → main 返回 → 进程退出 →
   守护线程随之结束，不会留下孤儿后端。
4. 如果启动前 8090 上已经有 AI Studio 在跑，本程序只做"附着"，绝不去停它；
   因此关闭窗口不会误杀别人的服务。
"""
import ctypes
import json
import logging
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

import uvicorn
import webview

HOST = "127.0.0.1"
PORT = 8090
BASE_URL = f"http://{HOST}:{PORT}"
STATUS_URL = f"{BASE_URL}/api/status"
WINDOW_TITLE = "AI Studio 工作台"

# 用脚本自身位置推导项目根目录，不依赖调用者的当前工作目录。
HERE = os.path.dirname(os.path.abspath(__file__))

READY_TIMEOUT = 30.0          # 后端就绪等待上限（秒）
READY_INTERVAL = 0.2          # 轮询间隔（秒）

logging.basicConfig(
    filename=os.path.join(HERE, "desktop.log"),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("desktop")


# --------------------------------------------------------------- 错误提示

def show_error(title, message):
    """pythonw 下没有控制台，用系统原生对话框把原因告诉用户。"""
    log.error("%s: %s", title, message)
    try:
        ctypes.windll.user32.MessageBoxW(None, str(message), str(title), 0x10)
    except Exception:
        # 极端情况下对话框也不可用，至少日志里有记录
        pass


# --------------------------------------------------------------- 服务探测

def port_open(host=HOST, port=PORT, timeout=0.3):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex((host, port)) == 0


def probe_status(timeout=1.5):
    """返回 (is_ai_studio, detail)。

    is_ai_studio 为 True 仅当 /api/status 返回 200 且 JSON 含 AI Studio 的
    状态字段。端口通但结构不符，说明 8090 被别的程序占了。
    """
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=timeout) as resp:
            if resp.status != 200:
                return False, f"/api/status 返回 {resp.status}"
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return False, f"/api/status HTTP {e.code}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"

    try:
        data = json.loads(raw)
    except Exception:
        return False, "/api/status 返回的不是 JSON"

    if not isinstance(data, dict):
        return False, "/api/status 返回结构不是对象"
    required = {"prompt_id", "status", "stage", "started", "error", "last"}
    missing = required - set(data)
    if missing:
        return False, "缺少 AI Studio 状态字段: " + ", ".join(sorted(missing))
    return True, "ok"


# --------------------------------------------------------------- 后端启动

class Backend:
    """在守护线程里跑 uvicorn，并记录失败原因。"""

    def __init__(self):
        self.thread = None
        self.error = None
        self._lock = threading.Lock()

    def _run(self):
        try:
            if HERE not in sys.path:
                sys.path.insert(0, HERE)
            from app import app  # 延迟导入：避免窗口进程在探测阶段就加载重模块

            config = uvicorn.Config(
                app,
                host=HOST,
                port=PORT,
                log_level="warning",
                log_config=None,      # pythonw 无 stdout，必须禁用默认日志配置
                reload=False,         # 禁止 reload（会额外起进程）
                workers=None,         # 单进程单 Worker
            )
            server = uvicorn.Server(config)
            server.run()
        except BaseException as e:  # 线程里的异常不会自动冒泡到主线程
            with self._lock:
                self.error = f"{type(e).__name__}: {e}"
            log.exception("backend thread crashed")

    def start(self):
        self.thread = threading.Thread(target=self._run, name="ai-studio-backend",
                                       daemon=True)
        self.thread.start()

    def failed(self):
        with self._lock:
            return self.error


def wait_ready(backend, timeout=READY_TIMEOUT):
    """轮询直到 /api/status 确认是本项目后端；期间检查线程是否已崩。"""
    deadline = time.time() + timeout
    last_detail = "尚未响应"
    while time.time() < deadline:
        err = backend.failed()
        if err:
            return False, f"后端线程启动失败：{err}"
        ok, detail = probe_status()
        if ok:
            return True, "ready"
        last_detail = detail
        time.sleep(READY_INTERVAL)
    return False, f"等待后端就绪超时（{timeout:.0f}s），最后状态：{last_detail}"


# ------------------------------------------------------------------ 主流程

def main():
    os.chdir(HERE)  # 让任何相对路径都以项目根为基准
    if HERE not in sys.path:
        sys.path.insert(0, HERE)

    started_here = False

    if port_open():
        ok, detail = probe_status()
        if ok:
            log.info("8090 已有 AI Studio 在运行，直接附着复用（不启动第二个后端）")
        else:
            show_error(
                "AI Studio 启动失败",
                f"端口 {PORT} 已被占用，但该服务不是 AI Studio。\n\n"
                f"探测结果：{detail}\n\n"
                "为避免端口冲突，本次不启动第二个后端。\n"
                "请关闭占用该端口的程序后重试。",
            )
            return 2
    else:
        log.info("8090 未运行，在守护线程中启动后端")
        backend = Backend()
        backend.start()
        started_here = True
        ok, detail = wait_ready(backend)
        if not ok:
            show_error(
                "AI Studio 启动失败",
                f"本地后端未能在 {READY_TIMEOUT:.0f} 秒内就绪。\n\n{detail}\n\n"
                f"详细日志：{os.path.join(HERE, 'desktop.log')}",
            )
            return 3
        log.info("后端就绪")

    try:
        webview.create_window(
            title=WINDOW_TITLE,
            url=BASE_URL,
            width=1440,
            height=920,
            min_size=(1100, 720),
            background_color="#0f172a",
            text_select=True,
            frameless=False,
        )
        webview.start(private_mode=False)
    except Exception as e:
        show_error(
            "AI Studio 窗口启动失败",
            f"无法创建原生窗口：{type(e).__name__}: {e}\n\n"
            "请确认已安装 Microsoft Edge WebView2 Runtime。",
        )
        return 4

    log.info("窗口已关闭（本次是否由本程序拉起后端=%s）", started_here)
    return 0


if __name__ == "__main__":
    sys.exit(main())
