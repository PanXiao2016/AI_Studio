# -*- coding: utf-8 -*-
"""AI Studio - 本地 2.5D 动画工作台后端

对接本地 ComfyUI (127.0.0.1:8188)，封装两套已定型工作流：
  Workflow_A_Keyframe_480x832.json  关键帧抽卡
  Workflow_B_Wan22_Loop_49f_480x832.json  首尾帧闭环循环视频
"""
import asyncio
import hashlib
from collections import deque
import json
import os
import random
import re
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field, replace
from fractions import Fraction
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from wsclient import WS as ComfyWS

COMFY = "http://127.0.0.1:8188"
CLIENT_ID = "ai-studio"
WORKFLOWS = r"G:\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI\user\default\workflows"
WF_A = os.path.join(WORKFLOWS, "Workflow_A_Keyframe_480x832.json")
WF_B = os.path.join(WORKFLOWS, "Workflow_B_Wan22_Loop_49f_480x832.json")
LORA_DIR = r"G:\Comfy-Desktop\ComfyUI-Shared\models\loras"
OUT_ROOT = r"D:\AI_Output\ComfyUI"
KEY_DIR = os.path.join(OUT_ROOT, "Keyframes")
INPUT_ROOT = r"G:\Comfy-Desktop\ComfyUI-Shared\input"
TPL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
TPL_ANIMATE = os.path.join(TPL_DIR, "animate_wan2.json")
TPL_I2I = os.path.join(TPL_DIR, "keyframe_i2i.json")
# ---- B4-2 Qwen-Image-2.1 Base 指令编辑（独立引擎，模板与组件与 SDXL 完全隔离）----
QWEN_DIR = os.path.join(TPL_DIR, "qwen21_instruction_edit")
TPL_QWEN_WF = os.path.join(QWEN_DIR, "workflow.json")
TPL_QWEN_TP = os.path.join(QWEN_DIR, "workflow_tp.json")
TPL_H3 = os.path.join(TPL_DIR, "h3_i2v_audio.json")
TPL_DUB = os.path.join(TPL_DIR, "mmaudio_v2a_api.json")
MUX_PS1 = os.path.join(TPL_DIR, "mmaudio_mux.ps1")
DRIVER_DIRS = [r"D:\Downloads\HYC", r"D:\AI创作\workflows\自制HYC"]
VIDEO_EXTS = (".mp4", ".webm", ".mov")
# Animate 驱动视频裁切窗口（与 templates/animate_wan2.json 节点 16 ImageCrop 一致）
CROP_W = 512
CROP_H = 896
HERE = os.path.dirname(os.path.abspath(__file__))

# ---- P1-2 / B1 数据层常量 ----
DB_PATH = os.path.join(HERE, "data", "studio.db")
SCHEMA_VERSION = 1
TERMINAL_STATES = frozenset(("succeeded", "failed", "canceled", "orphaned"))
ACTIVE_STATES = frozenset(("queued", "submitting", "submitted", "running", "muxing",
                           "unknown_unreachable"))
MAX_QUEUE = 16                 # 排队容量上限；满时返回 409 queue_full
TASK_WAIT_S = 3600.0           # Worker 单次等待窗口；超时后对账，不释放执行权
RECONCILE_INTERVAL_S = 10.0    # unknown_unreachable 周期对账间隔
LEGACY_ORPHAN_ERROR = ("执行结果无法确认，并非已确认失败；"
                       "请查询 /api/tasks/{task_id} 获取真实状态。")
LEGACY_UNREACHABLE_ERROR = ("ComfyUI 当前不可达，执行结果尚无法确认；"
                            "恢复连接后查询任务详情 /api/tasks/{task_id}。")

DEFAULT_POS = ("masterpiece, best quality, absurdres, 2.5d style, semi-realistic anime, "
               "1girl, solo, upper body, looking at viewer, detailed eyes, soft lighting, "
               "rim light, glossy skin, depth of field, clean background")
DEFAULT_NEG = ("lowres, bad anatomy, bad hands, text, error, missing fingers, extra digit, "
               "fewer digits, cropped, worst quality, low quality, normal quality, jpeg artifacts, "
               "signature, watermark, username, blurry, 3d render, flat color")
DEFAULT_MOTION = ("smooth rhythmic motion, subtle breathing, gentle hair swaying, blinking eyes, "
                  "soft body bounce, locked static camera, consistent character face and outfit, "
                  "seamless loop, high quality anime animation")

STAGES_A = {"7": "关键帧采样", "10": "面部修复", "11": "保存图片"}
STAGES_B = {"13": "首尾帧编码", "14": "阶段 1/4 高噪采样", "15": "阶段 2/4 低噪采样",
            "16": "VAE 解码", "18": "阶段 3/4 2x 超分", "17": "阶段 4/4 RIFE 补帧",
            "19": "封装 MP4"}
STAGES_ANIMATE = {"10": "读取驱动视频", "16": "裁切画面", "6": "文本编码", "7": "文本编码",
                  "11": "动作编码", "12": "动作采样", "13": "裁掉引导帧",
                  "14": "VAE 解码", "15": "封装 MP4"}
STAGES_T2V = {"10": "空潜变量", "11": "高噪采样", "12": "低噪采样", "14": "VAE 解码",
              "15": "RIFE 补帧", "16": "2x 超分", "17": "封装 MP4"}
STAGES_REF2V = {"5": "参考图", "6": "参考编码", "11": "采样", "12": "VAE 解码",
                "13": "音频解码", "14": "封装 MP4"}
STAGES_DUB = {"1": "读取视频", "2": "加载音频模型", "3": "加载特征提取",
              "4": "音频采样", "5": "保存音轨"}
STAGES_H3 = {"200": "读取首帧", "128": "文本编码", "131": "音画潜变量", "124": "调度",
             "125": "音画同步采样", "122": "视频解码", "121": "音频解码", "142": "封装 MP4"}
# B4-2：Qwen 指令编辑的执行阶段（按角色标签登记；节点 ID 在任务入队时由绑定解析结果填充）
STAGES_QWEN = {}


def stage_table(kind, paradigm):
    if kind == "keyframe" and paradigm == "qwen_edit":
        return STAGES_QWEN
    if kind == "keyframe":
        return STAGES_A
    if kind == "dub":
        return STAGES_DUB
    return {"animate": STAGES_ANIMATE, "t2v": STAGES_T2V, "h3": STAGES_H3,
            "ref2v": STAGES_REF2V}.get(paradigm, STAGES_B)

MODEL_PAIRS = {
    "q4": ("DasiwaWAN22I2V14BTastysinV8_q4High.gguf",
           "DasiwaWAN22I2V14BTastysinV8_q4Low.gguf"),
    "q8": ("wan22EnhancedNSFWSVICamera_nsfwFASTMOVEV2Q8H.gguf",
           "wan22EnhancedNSFWSVICamera_nsfwFASTMOVEV2Q8L.gguf"),
}
MODEL_LABELS = {"q4": "Dasiwa Q4 · 8.99GB×2（默认，8GB 稳）",
                "q8": "Wan22Enhanced Q8 · 14.35GB×2（未实测）"}

app = FastAPI(title="AI Studio")
app.mount("/media", StaticFiles(directory=OUT_ROOT), name="media")
app.mount("/input", StaticFiles(directory=INPUT_ROOT), name="input")

_lock = threading.Lock()
STATE = {"prompt_id": None, "kind": None, "node": None, "stage": "空闲",
         "status": "idle", "started": None, "error": None, "last": None}
_OI = {"data": None, "ts": 0}

# ---- P1-2 / B1：运行时任务索引（非真相源）----
TASKS = {}        # task_id -> TaskRecord，仅活动 / 待对账任务
PID_INDEX = {}    # prompt_id -> task_id
STORE = None      # TaskStore 实例，由 _startup 初始化
QUEUE = deque()   # task_id FIFO 队列
QUEUE_CV = threading.Condition()   # 队列生产者/Worker 同步
_TASK_CV = threading.Condition()   # 任务终态通知
CLAIMED = set()                    # Worker 已认领（取消不可再报成功）
_FINISH_CLAIMED = set()            # 完成认领，保证 finish_task 幂等
_MUX_CLAIMED = set()               # 混流认领，保证 DUB 只启动一次
_CLAIM_LOCK = threading.RLock()    # 上述集合的统一锁
_TASK_LOCKS = {}                   # task_id -> RLock，按任务隔离的字段级同步
_TASK_LOCKS_GUARD = threading.Lock()
LEGACY_CURRENT_ID = None           # 旧前端当前展示任务的 task_id


def task_lock(task_id):
    with _TASK_LOCKS_GUARD:
        return _TASK_LOCKS.setdefault(task_id, threading.RLock())


@dataclass
class TaskRecord:
    """单个生成任务的元数据。task_id 与 ComfyUI prompt_id 严格分离。"""
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    prompt_id: str | None = None
    kind: str = "video"                 # keyframe | video | dub
    paradigm: str | None = None
    workflow_id: str = ""
    workflow_sha: str = ""
    params_json: str = "{}"
    seed: int | None = None
    guard_json: str | None = None
    status: str = "queued"
    stage: str = "排队中"
    node: str | None = None
    timeline_json: str = "[]"
    created_at: float = field(default_factory=time.time)
    submitted_at: float | None = None
    started_at: float | None = None
    finished_at: float | None = None
    outputs_json: str = "[]"
    error: str | None = None
    cancel_requested: int = 0
    mux_state: str | None = None
    mux_output: str | None = None

    _COLS = ("task_id", "prompt_id", "kind", "paradigm", "workflow_id", "workflow_sha",
             "params_json", "seed", "guard_json", "status", "stage", "node",
             "timeline_json", "created_at", "submitted_at", "started_at", "finished_at",
             "outputs_json", "error", "cancel_requested", "mux_state", "mux_output")

    def to_row(self):
        return tuple(getattr(self, c) for c in self._COLS)

    @classmethod
    def from_row(cls, row):
        if row is None:
            return None
        return cls(**{c: row[c] for c in cls._COLS})


class TaskStore:
    """SQLite 持久化真相源。写入必须先提交 DB，再更新内存索引。"""

    def __init__(self, path=DB_PATH):
        self.path = path
        self._wlock = threading.RLock()
        self._conn = None

    def connect(self):
        if self._conn is not None:
            return self._conn
        parent = os.path.dirname(self.path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        self._conn = conn
        return conn

    def init_schema(self):
        """幂等初始化；已有不兼容库一律拒绝，不静默覆盖。"""
        conn = self.connect()
        with self._wlock:
            try:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
                if cols and cols != set(TaskRecord._COLS):
                    raise RuntimeError("已有 tasks 表结构不兼容，拒绝覆盖")
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS tasks (
                        task_id TEXT PRIMARY KEY,
                        prompt_id TEXT UNIQUE,
                        kind TEXT NOT NULL,
                        paradigm TEXT,
                        workflow_id TEXT NOT NULL,
                        workflow_sha TEXT,
                        params_json TEXT NOT NULL,
                        seed INTEGER,
                        guard_json TEXT,
                        status TEXT NOT NULL,
                        stage TEXT NOT NULL DEFAULT '',
                        node TEXT,
                        timeline_json TEXT NOT NULL DEFAULT '[]',
                        created_at REAL NOT NULL,
                        submitted_at REAL,
                        started_at REAL,
                        finished_at REAL,
                        outputs_json TEXT NOT NULL DEFAULT '[]',
                        error TEXT,
                        cancel_requested INTEGER NOT NULL DEFAULT 0,
                        mux_state TEXT,
                        mux_output TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_tasks_status  ON tasks(status);
                    CREATE INDEX IF NOT EXISTS idx_tasks_prompt  ON tasks(prompt_id);
                    CREATE TABLE IF NOT EXISTS meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );
                """)
                row = conn.execute(
                    "SELECT value FROM meta WHERE key='schema_version'").fetchone()
                if row is None:
                    conn.execute("INSERT INTO meta(key,value) VALUES('schema_version',?)",
                                 (str(SCHEMA_VERSION),))
                elif int(row[0]) != SCHEMA_VERSION:
                    raise RuntimeError(
                        f"数据库 schema_version={row[0]} 与当前 {SCHEMA_VERSION} 不兼容")
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
        return self

    def insert(self, task):
        conn = self.connect()
        with self._wlock:
            try:
                conn.execute("INSERT INTO tasks (" + ",".join(TaskRecord._COLS) +
                             ") VALUES (" + ",".join("?" for _ in TaskRecord._COLS) + ")",
                             task.to_row())
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
        TASKS[task.task_id] = task
        return task

    def get(self, task_id):
        """返回副本，避免调用方直接改动 TASKS 中的共享可变对象。"""
        with task_lock(task_id):
            if task_id in TASKS:
                return replace(TASKS[task_id])
            row = self.connect().execute(
                "SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            return TaskRecord.from_row(row)

    def patch(self, task_id, *, force=False, **fields):
        """字段级原子更新：DB 先提交，再同步 TASKS 缓存。

        默认禁止用非终态覆盖已确认终态，也禁止两个不同终态互相覆盖；
        force=True 仅供显式人工确认使用。
        """
        fields = {k: v for k, v in fields.items()
                  if k in TaskRecord._COLS and k != "task_id"}
        if not fields:
            return self.get(task_id)
        with task_lock(task_id):
            conn = self.connect()
            with self._wlock:
                try:
                    row = conn.execute(
                        "SELECT status FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                    if row is None:
                        return None
                    cur_status = row["status"]
                    new_status = fields.get("status")
                    if not force and cur_status in TERMINAL_STATES:
                        # 终态后拒绝任何旧事件回写：状态、阶段、节点、时间线
                        for k in ("status", "stage", "node", "timeline_json"):
                            fields.pop(k, None)
                    if not fields:
                        return self.get(task_id)
                    conn.execute(
                        "UPDATE tasks SET " + ",".join(f"{k}=?" for k in fields) +
                        " WHERE task_id=?",
                        tuple(fields.values()) + (task_id,))
                    conn.commit()
                except Exception:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    raise
                cached = TASKS.get(task_id)
                if cached is not None:
                    for k, v in fields.items():
                        setattr(cached, k, v)
            return self.get(task_id)

    def update(self, task):
        """兼容旧调用：转为字段级 patch，保留终态保护。"""
        return self.patch(task.task_id, **{
            c: getattr(task, c) for c in TaskRecord._COLS if c != "task_id"})

    # ---- 执行权占用（持久化在 meta 表，不改 DDL）----
    def exec_owner(self):
        row = self.connect().execute(
            "SELECT value FROM meta WHERE key='execution_owner'").fetchone()
        return row["value"] if row and row["value"] else None

    def claim_exec(self, task_id):
        """仅当无 owner 或 owner 就是自己时占用成功。"""
        conn = self.connect()
        with self._wlock:
            try:
                row = conn.execute(
                    "SELECT value FROM meta WHERE key='execution_owner'").fetchone()
                cur = row["value"] if row and row["value"] else None
                if cur and cur != task_id:
                    return False
                conn.execute(
                    "INSERT OR REPLACE INTO meta(key,value) VALUES('execution_owner',?)",
                    (task_id,))
                conn.commit()
                return True
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise

    def release_exec(self, task_id):
        conn = self.connect()
        with self._wlock:
            try:
                row = conn.execute(
                    "SELECT value FROM meta WHERE key='execution_owner'").fetchone()
                if not row or row["value"] != task_id:
                    return False
                conn.execute(
                    "INSERT OR REPLACE INTO meta(key,value) VALUES('execution_owner','')")
                conn.commit()
                return True
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise

    def bind_prompt(self, task_id, prompt_id, guard=None):
        """绑定 ComfyUI prompt_id；UNIQUE 冲突即失败，不覆盖已有绑定。"""
        conn = self.connect()
        at = time.time()
        gj = json.dumps(guard, ensure_ascii=False) if guard is not None else None
        with self._wlock:
            try:
                cur = conn.execute(
                    "UPDATE tasks SET prompt_id=?, submitted_at=?, guard_json=?, "
                    "status='submitted' WHERE task_id=? AND prompt_id IS NULL",
                    (prompt_id, at, gj, task_id))
                if cur.rowcount != 1:
                    raise RuntimeError("prompt_id 绑定失败（任务不存在或已绑定）")
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
        with task_lock(task_id):
            task = TASKS.get(task_id)
            if task is not None:
                task.prompt_id = prompt_id
                task.submitted_at = at
                task.guard_json = gj
                task.status = "submitted"
            PID_INDEX[prompt_id] = task_id
            return replace(task) if task is not None else None

    def list_tasks(self, limit=50, status=None):
        sql = "SELECT * FROM tasks"
        args = []
        if status:
            sql += " WHERE status=?"
            args.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(limit)
        return [TaskRecord.from_row(r) for r in self.connect().execute(sql, args)]

    def rebuild_indexes(self):
        """仅加载活动 / 待对账任务，终态历史按需从 SQLite 读取。"""
        TASKS.clear()
        PID_INDEX.clear()
        ph = ",".join("?" for _ in TERMINAL_STATES)
        rows = self.connect().execute(
            f"SELECT * FROM tasks WHERE status NOT IN ({ph}) ORDER BY created_at",
            tuple(TERMINAL_STATES)).fetchall()
        for r in rows:
            t = TaskRecord.from_row(r)
            TASKS[t.task_id] = t
            if t.prompt_id:
                PID_INDEX[t.prompt_id] = t.task_id
        return len(TASKS)

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None


def legacy_view(task, now=None):
    """把 TaskRecord 投影成旧前端兼容视图（纯函数，不修改入参，不写 DB）。

    兼容映射不是真相：orphaned / unknown_unreachable 借用 error 状态码仅用于
    解除前端按钮锁；真实状态仍由 TaskRecord / SQLite / /api/tasks 提供。
    """
    t_now = time.time() if now is None else now
    try:
        outs = json.loads(task.outputs_json) if task.outputs_json else []
    except Exception:
        outs = []
    try:
        tl = json.loads(task.timeline_json) if task.timeline_json else []
    except Exception:
        tl = []
    try:
        guard = json.loads(task.guard_json) if task.guard_json else None
    except Exception:
        guard = None

    out = {
        "task_id": task.task_id,
        "prompt_id": task.prompt_id,
        "kind": task.kind,
        "paradigm": task.paradigm,
        "node": task.node,
        "guard": guard,
        "timeline": tl,
        "last": outs[0] if outs else None,
        "started": task.started_at,
        "elapsed": round(t_now - task.started_at, 1)
                   if task.started_at and t_now > task.started_at else None,
    }

    s = task.status
    if s in ("queued", "submitting", "submitted", "running", "muxing"):
        out.update(status="running", stage=task.stage or "排队中", error=None)
    elif s == "succeeded":
        out.update(status="done", stage="完成", error=None)
    elif s == "failed":
        out.update(status="error", stage="失败", error=task.error)
    elif s == "canceled":
        out.update(status="error", stage="已取消", error=task.error)
    elif s == "orphaned":
        # 仅兼容投影借 error 解锁；内部状态与 DB 仍是 orphaned
        out.update(status="error", stage="结果待确认",
                   error=LEGACY_ORPHAN_ERROR.format(task_id=task.task_id))
    elif s == "unknown_unreachable":
        # 不转 orphaned，也不宣称失败
        out.update(status="error", stage="后端不可达，状态未知",
                   error=LEGACY_UNREACHABLE_ERROR.format(task_id=task.task_id))
    else:
        out.update(status="idle", stage=s, error=task.error)
    return out


# ---- P1-2 / B2：持久化队列 + 单 Worker ----

def _task_params(task):
    try:
        return json.loads(task.params_json) if task.params_json else {}
    except Exception:
        return {}


def task_api(task):
    return _task_params(task).get("api", {})


def task_dub(task):
    return _task_params(task).get("dub", {})


def notify_terminal():
    with _TASK_CV:
        _TASK_CV.notify_all()


def choose_legacy_task():
    """多任务时旧前端展示哪一个：优先活动任务中最新的，否则最近终态。"""
    active = [t for t in TASKS.values() if t.status in ACTIVE_STATES]
    if active:
        return max(active, key=lambda t: t.created_at)
    rows = STORE.list_tasks(limit=1) if STORE is not None else []
    return rows[0] if rows else None


def publish_legacy(task=None):
    """用 legacy_view 更新旧 STATE 投影；兼容值不写 DB、不参与调度。"""
    global LEGACY_CURRENT_ID
    if task is None:
        task = choose_legacy_task()
    if task is None:
        return
    LEGACY_CURRENT_ID = task.task_id
    view = legacy_view(task)
    with _lock:
        STATE.update(view)


def set_task_status(task_id, status, **fields):
    if STORE is None:
        return None
    t = STORE.patch(task_id, status=status, **fields)
    if t is None:
        return None
    publish_legacy(t)
    if status in TERMINAL_STATES:
        notify_terminal()
    return t


def enqueue_task(kind, paradigm, api, request_params, workflow_id="", workflow_sha="",
                 seed=None, dub=None):
    """登记任务 → 持久化 queued → 入队 → 202。DB 成功后才放入队列。"""
    if STORE is None:
        raise HTTPException(503, "任务存储未就绪")
    payload = {"request": request_params or {}, "api": api or {}}
    if dub:
        payload["dub"] = dub
    task = TaskRecord(kind=kind, paradigm=paradigm, workflow_id=workflow_id,
                      workflow_sha=workflow_sha,
                      params_json=json.dumps(payload, ensure_ascii=False),
                      seed=seed, status="queued", stage="排队中")
    # R5：容量检查 + DB 登记 + 入队在同一把锁内，消除并发窗口
    with QUEUE_CV:
        if len(QUEUE) >= MAX_QUEUE:
            raise HTTPException(409, {"reason": "queue_full", "queue_len": len(QUEUE),
                                      "max": MAX_QUEUE})
        STORE.insert(task)                   # DB 先提交
        try:
            QUEUE.append(task.task_id)
        except Exception as e:
            # DB 已登记但入队失败：明确置 failed，不留无法调度的 queued
            set_task_status(task.task_id, "failed",
                            error=f"入队失败: {type(e).__name__}", finished_at=time.time())
            raise HTTPException(500, "任务登记后入队失败")
        position = len(QUEUE)
        QUEUE_CV.notify()
    resp = {"task_id": task.task_id, "status": "queued", "position": position,
            "kind": kind}
    if dub and "duration" in dub:
        resp["duration"] = dub["duration"]
    return JSONResponse(status_code=202, content=resp)


def history_outcome(hist, pid):
    """解析 ComfyUI history 的实际状态；不确定返回 'unknown'。"""
    entry = hist.get(pid) if isinstance(hist, dict) else None
    if not isinstance(entry, dict):
        return "unknown"
    st = entry.get("status")
    s = st.get("status_str") if isinstance(st, dict) else entry.get("status_str")
    if s == "success":
        return "success"
    if s in ("error", "failed", "fail"):
        return "error"
    # 部分版本用 messages 里的 event 标记失败
    if isinstance(st, dict):
        for m in st.get("messages", []) or []:
            if isinstance(m, (list, tuple)) and m and m[0] == "execution_error":
                return "error"
    return "unknown"


def _history_error(hist, pid):
    entry = hist.get(pid) if isinstance(hist, dict) else None
    if not isinstance(entry, dict):
        return "执行失败"
    st = entry.get("status") if isinstance(entry.get("status"), dict) else {}
    for m in st.get("messages", []) or []:
        if isinstance(m, (list, tuple)) and len(m) > 1 and isinstance(m[1], dict):
            msg = m[1].get("exception_message")
            if msg:
                return str(msg)[:300]
    return "执行失败"


def finish_from_history(task_id):
    """由 history 驱动的完成：只有明确成功/失败才转终态。"""
    t = STORE.get(task_id)
    if t is None or not t.prompt_id or t.status in TERMINAL_STATES or t.status == "muxing":
        return
    try:
        h = http_json("/history/" + t.prompt_id, timeout=15)
    except Exception:
        return
    outcome = history_outcome(h, t.prompt_id)
    if outcome == "success":
        finish_task(task_id, True)
    elif outcome == "error":
        finish_task(task_id, False, _history_error(h, t.prompt_id))
    # unknown 保持不确定，不猜成功


def reconcile_one(task_id):
    """对单个等待中的任务对账；不改变未确认任务的执行权。"""
    t = STORE.get(task_id)
    if t is None or not t.prompt_id or t.status in TERMINAL_STATES:
        return
    try:
        q = http_json("/queue", timeout=10)
        live = {i[1] for i in q.get("queue_running", [])} \
             | {i[1] for i in q.get("queue_pending", [])}
    except Exception:
        # P1-3：后端不可达 -> 明确的不确定状态，写入 DB + 内存，通知等待线程；
        # 执行权占用保持不变，由周期对账继续接管，绝不判定成功/失败。
        cur = STORE.get(task_id)
        if cur and cur.status not in TERMINAL_STATES:
            cur = STORE.patch(task_id, status="unknown_unreachable",
                              stage="后端不可达，状态未知")
            publish_legacy(cur)
            notify_terminal()
        return
    if t.prompt_id in live:
        return                              # 仍在执行，保持占用
    finish_from_history(task_id)
    # 若 history 也不确定，保持当前状态与执行权，不往下调度


def wait_terminal(task_id):
    """R1：只有确认终态且执行权已释放才返回；超时只触发对账。"""
    while True:
        t = STORE.get(task_id)
        terminal = t is None or t.status in TERMINAL_STATES
        owner = STORE.exec_owner() if STORE is not None else None
        if terminal and owner != task_id:
            return
        deadline = time.time() + TASK_WAIT_S
        while time.time() < deadline:
            with _TASK_CV:
                _TASK_CV.wait(timeout=min(1.0, max(0.05, deadline - time.time())))
            t = STORE.get(task_id)
            owner = STORE.exec_owner() if STORE is not None else None
            if (t is None or t.status in TERMINAL_STATES) and owner != task_id:
                return
        reconcile_one(task_id)              # 超时对账，失败保持不确定并继续阻塞


def wait_exec_released(task_id):
    """提交结果不确定且无可靠 prompt_id 时，阻塞到显式人工解除。"""
    while STORE is not None and STORE.exec_owner() == task_id:
        with _TASK_CV:
            _TASK_CV.wait(timeout=1.0)


def dub_output_name(task):
    """R8：同一源视频的多个配音任务使用不同产物名。"""
    stem = os.path.splitext(os.path.basename(task_dub(task).get("video", "")))[0]
    return f"{stem}_{task.task_id[:8]}_音效.mp4"


def claim_finish(task_id):
    """R3：同一任务只允许一个完成流程认领。"""
    with _CLAIM_LOCK:
        if task_id in _FINISH_CLAIMED:
            return False
        t = STORE.get(task_id)
        if t is None or t.status in TERMINAL_STATES or t.status == "muxing":
            return False
        _FINISH_CLAIMED.add(task_id)
        return True


def start_mux(task_id, audio):
    """R3：DUB 混流只允许启动一次。"""
    with _CLAIM_LOCK:
        if task_id in _MUX_CLAIMED:
            return False
        _MUX_CLAIMED.add(task_id)
    threading.Thread(target=_dub_mux_task, args=(task_id, audio), daemon=True).start()
    return True


def _dub_mux_task(task_id, audio):
    """混流上下文全部来自 TaskRecord，不使用全局 DUB。"""
    task = STORE.get(task_id)
    if task is None:
        return
    src = task_dub(task).get("video", "")
    out = os.path.join(OUT_ROOT, dub_output_name(task))
    try:
        audio_abs = os.path.join(OUT_ROOT, audio.get("subfolder", ""), audio["filename"])
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-File", MUX_PS1, "-Video", src, "-Audio", audio_abs,
                            "-Out", out], capture_output=True, text=True, timeout=600)
        ok = r.returncode == 0 and os.path.isfile(out)
        fields = {"mux_state": "done" if ok else "error",
                  "mux_output": os.path.basename(out) if ok else None,
                  "status": "succeeded" if ok else "failed",
                  "error": None if ok else (r.stderr or "")[-300:]}
        if ok:
            fields["outputs_json"] = json.dumps(
                [{"filename": os.path.basename(out), "type": "output"}], ensure_ascii=False)
    except Exception as e:
        fields = {"mux_state": "error", "status": "failed", "error": str(e)[:300]}
    fields["finished_at"] = time.time()
    task = STORE.patch(task_id, **fields)
    STORE.release_exec(task_id)
    publish_legacy(task)
    notify_terminal()


def finish_task(task_id, ok=None, error=None):
    """R3/R7：认领后完成；ok=None 时只按 history 明确状态判定。"""
    if not claim_finish(task_id):
        return
    task = STORE.get(task_id)
    outputs, audio, hist = [], None, {}
    for attempt in range(4):
        try:
            hist = http_json("/history/" + str(task.prompt_id))
            h = hist.get(task.prompt_id, {}) if isinstance(hist, dict) else {}
            for _nid, o in h.get("outputs", {}).items():
                for key in ("images", "gifs"):
                    outputs.extend(o.get(key, []))
                if o.get("audio"):
                    audio = o["audio"][0]
        except Exception:
            pass
        if ok is None:
            outcome = history_outcome(hist, task.prompt_id)
            if outcome == "unknown":
                time.sleep(1.0)
                continue
            ok = (outcome == "success")
            if not ok and not error:
                error = _history_error(hist, task.prompt_id)
        if not (ok and task.kind == "dub" and audio is None):
            break
        time.sleep(1.0)

    if ok is None:
        # 结果不确定：释放认领，保留当前状态，等后续对账
        with _CLAIM_LOCK:
            _FINISH_CLAIMED.discard(task_id)
        return

    if ok and task.kind == "dub" and audio:
        task = STORE.patch(task_id, outputs_json=json.dumps(outputs, ensure_ascii=False),
                           mux_state="pending", status="muxing", stage="混流中")
        publish_legacy(task)
        start_mux(task_id, audio)
        return

    # 远端已明确终态：先落库，再释放执行权，最后通知等待线程
    task = STORE.patch(task_id, status=("succeeded" if ok else "failed"),
                       stage=("完成" if ok else "失败"), error=error,
                       finished_at=time.time(),
                       outputs_json=json.dumps(outputs, ensure_ascii=False))
    STORE.release_exec(task_id)
    publish_legacy(task)
    notify_terminal()


def process_event(msg):
    """WS 事件按 prompt_id → task_id 路由，不依赖单一 STATE.prompt_id。"""
    typ = msg.get("type")
    data = msg.get("data", {}) or {}
    pid = data.get("prompt_id")
    if not pid:
        return
    task_id = PID_INDEX.get(pid)
    if not task_id:
        return
    task = STORE.get(task_id) if STORE is not None else None
    if task is None or task.status in TERMINAL_STATES or task.status == "muxing":
        return
    if typ == "executing":
        node = data.get("node")
        if node is None:
            finish_from_history(task_id)   # executing=null 不代表成功，按 history 判定
            return
        now = time.time()
        # P1-4：在同一把按任务锁内完成读取→合并→写入，避免旧快照覆盖新状态
        with task_lock(task_id):
            cur = STORE.get(task_id)
            if cur is None or cur.status in TERMINAL_STATES or cur.status == "muxing":
                return
            patch = {"node": str(node), "started_at": cur.started_at or now}
            if not cur.started_at:
                patch["status"] = "running"
            try:
                patch["stage"] = stage_table(cur.kind, cur.paradigm).get(str(node), cur.stage)
            except Exception:
                pass
            try:
                tl = json.loads(cur.timeline_json) if cur.timeline_json else []
            except Exception:
                tl = []
            tl.append({"node": str(node), "t": round(now - (cur.started_at or now), 2)})
            patch["timeline_json"] = json.dumps(tl)
            cur = STORE.patch(task_id, **patch)
            publish_legacy(cur)
    elif typ == "execution_success":
        finish_task(task_id, True)
    elif typ == "execution_error":
        finish_task(task_id, False, data.get("exception_message", "执行错误"))


def poll_active_tasks():
    """轮询兜底：只查仍需要追踪的任务。"""
    if STORE is None:
        return
    for t in list(TASKS.values()):
        if t.status in ("submitted", "running") and t.prompt_id:
            finish_from_history(t.task_id)   # 按 history 实际状态判定，不猜成功


def _worker_once(task_id=None):
    """取一个任务并推进；执行权占用先于任何 /prompt 调用持久化。"""
    with QUEUE_CV:
        if task_id is None:
            if not QUEUE:
                return False
            owner = STORE.exec_owner() if STORE is not None else None
            if owner:
                return False                 # 不变量 A：有占用就不消费队列
            task_id = QUEUE.popleft()
        CLAIMED.add(task_id)                 # R4：认领后取消不可再报成功
    try:
        task = STORE.get(task_id) if STORE is not None else None
        if task is None or task.status != "queued":
            return True
        if task.cancel_requested:
            set_task_status(task_id, "canceled", finished_at=time.time())
            return True

        # 先占用执行权，再做任何可能影响远端任务的动作
        if not STORE.claim_exec(task_id):
            with QUEUE_CV:
                if task_id not in QUEUE:
                    QUEUE.append(task_id)
            return False

        set_task_status(task_id, "submitting", stage="准备提交")
        try:
            guard = vram_guard()
        except Exception as e:
            guard = {"freed": False, "fallback": True, "reason": str(e)[:80]}

        try:
            res = http_json("/prompt", {"prompt": task_api(task), "client_id": CLIENT_ID})
            pid = res["prompt_id"]
            STORE.bind_prompt(task_id, pid, guard)   # DB 先，PID_INDEX 后
            publish_legacy(STORE.get(task_id))
        except ComfyRejected as e:
            # 明确 4xx：ComfyUI 确定未接受，可以释放执行权
            set_task_status(task_id, "failed",
                            error=f"ComfyUI 拒绝({e.status}): {str(e.detail)[:300]}",
                            finished_at=time.time())
            STORE.release_exec(task_id)
            notify_terminal()
            return True
        except Exception as e:
            # 提交结果不确定：保留执行权，绝不自动重提，阻塞至人工确认
            reason = getattr(e, "reason", f"{type(e).__name__}: {str(e)[:120]}")
            cur = STORE.get(task_id)
            st = "unknown_unreachable" if cur and cur.prompt_id else "orphaned"
            set_task_status(task_id, st,
                            stage=("后端不可达，状态未知" if st == "unknown_unreachable"
                                   else "提交结果待确认"),
                            error=f"提交结果不确定，未自动重提: {reason}",
                            finished_at=time.time())
            wait_exec_released(task_id)      # fail-closed：等显式人工解除
            return True

        wait_terminal(task_id)               # 确认终态且执行权释放才返回
        return True
    finally:
        with QUEUE_CV:
            CLAIMED.discard(task_id)


def worker_loop():
    """唯一 GPU Worker：先确认无执行占用，再消费队列。"""
    while True:
        with QUEUE_CV:
            while not QUEUE:
                QUEUE_CV.wait(timeout=1.0)
            owner = STORE.exec_owner() if STORE is not None else None
            if owner:
                QUEUE_CV.wait(timeout=1.0)    # 不变量 D：有占用就不提交新任务
                continue
        try:
            _worker_once()
        except Exception:
            time.sleep(1.0)   # 单任务异常不得拖垮 Worker


def cancel_task(task_id):
    """R4：与 Worker 取任务共用 QUEUE_CV，取消认领是原子的。"""
    t = STORE.get(task_id) if STORE is not None else None
    if t is None:
        raise HTTPException(404, "任务不存在")
    if t.status in TERMINAL_STATES:
        raise HTTPException(409, {"reason": "already_terminal", "status": t.status})
    if t.status != "queued":
        # 已认领/已提交/运行中：一律不报取消成功，也不调全局 /interrupt
        raise HTTPException(409, {"reason": "cancel_running_unsupported",
                                  "message": "暂不支持取消已提交或运行中的任务"})
    with QUEUE_CV:
        in_queue = task_id in QUEUE
        if in_queue:
            QUEUE.remove(task_id)
        claimed = task_id in CLAIMED
    if claimed:
        # Worker 已认领，不能再报告取消成功
        raise HTTPException(409, {"reason": "already_claimed",
                                  "message": "任务已被 Worker 认领，无法取消"})
    if in_queue:
        set_task_status(task_id, "canceled", finished_at=time.time())
        notify_terminal()
        return {"task_id": task_id, "status": "canceled"}
    # 已提交/运行中：本批不调用全局 /interrupt，避免误伤其他调用者
    raise HTTPException(409, {"reason": "cancel_running_unsupported",
                              "message": "暂不支持取消已提交或运行中的任务"})


def _requeue_queued():
    """R2：queued 的恢复不依赖 ComfyUI 可达性；幂等，不重复入队。"""
    if STORE is None:
        return
    for t in STORE.list_tasks(limit=1000):
        if t.status != "queued":
            continue
        payload = _task_params(t)
        if not (payload.get("api") and t.workflow_id):
            set_task_status(t.task_id, "failed",
                            error="参数快照缺失，无法恢复", finished_at=time.time())
            continue
        with QUEUE_CV:
            if t.task_id not in QUEUE and t.task_id not in CLAIMED:
                QUEUE.append(t.task_id)
    with QUEUE_CV:
        QUEUE_CV.notify_all()


def _live_pids():
    q = http_json("/queue", timeout=10)
    return {i[1] for i in q.get("queue_running", [])} \
         | {i[1] for i in q.get("queue_pending", [])}


def reconcile_unknown():
    """R2：ComfyUI 恢复后，对 unknown_unreachable 重新对账。"""
    if STORE is None:
        return
    pending = [t for t in STORE.list_tasks(limit=1000)
               if t.status == "unknown_unreachable"]
    if not pending:
        return
    try:
        live = _live_pids()
    except Exception:
        return                              # 仍不可达，保留真实状态
    for t in pending:
        if not t.prompt_id:
            set_task_status(t.task_id, "orphaned",
                            error="无 prompt_id，无法对账", finished_at=time.time())
            continue
        if t.prompt_id in live:
            PID_INDEX[t.prompt_id] = t.task_id
            set_task_status(t.task_id, "running", stage="连接恢复，继续追踪")
            continue
        finish_from_history(t.task_id)
        after = STORE.get(t.task_id)
        if after and after.status == "unknown_unreachable":
            set_task_status(t.task_id, "orphaned",
                            error="队列与历史均无明确结果，等待人工确认",
                            finished_at=time.time())


def reconcile_loop():
    """周期对账：仅处理 unknown_unreachable，不自动重提任何任务。"""
    while True:
        try:
            reconcile_unknown()
        except Exception:
            pass
        time.sleep(RECONCILE_INTERVAL_S)


def _restore_exec_owner():
    """启动时先恢复执行占用：宁可阻塞，不把不确定任务放行。"""
    owner = STORE.exec_owner()
    if owner:
        return owner
    uncertain = [t for t in STORE.list_tasks(limit=1000)
                 if t.status in ("submitting", "submitted", "running", "muxing",
                                 "orphaned", "unknown_unreachable")]
    if uncertain:
        newest = max(uncertain, key=lambda t: t.created_at)
        STORE.claim_exec(newest.task_id)
        return newest.task_id
    return None


def recover_tasks():
    """启动对账；先恢复执行占用，再恢复 queued，Worker 由占用状态门控。"""
    if STORE is None:
        return
    _restore_exec_owner()                   # 不变量 D：先占用后排队
    _requeue_queued()                       # queued 留在队列，但不被 Worker 消费
    try:
        live = _live_pids()
    except Exception:
        for t in STORE.list_tasks(limit=1000):
            if t.status in ACTIVE_STATES and t.status != "queued":
                set_task_status(t.task_id, "unknown_unreachable",
                                stage="后端不可达，状态未知")
        return

    for t in STORE.list_tasks(limit=1000):
        if t.status == "queued":
            continue                        # 已由 _requeue_queued 处理
        if t.status == "submitting":
            set_task_status(t.task_id, "orphaned",
                            error="提交阶段中断，未自动重提", finished_at=time.time())
        elif t.status in ("submitted", "running", "unknown_unreachable"):
            if not t.prompt_id:
                set_task_status(t.task_id, "orphaned",
                                error="无 prompt_id，无法对账", finished_at=time.time())
            elif t.prompt_id in live:
                PID_INDEX[t.prompt_id] = t.task_id
                if t.status != "running":
                    set_task_status(t.task_id, "running", stage="恢复追踪")
            else:
                finish_from_history(t.task_id)
                after = STORE.get(t.task_id)
                if after and after.status in ("submitted", "running", "unknown_unreachable"):
                    set_task_status(t.task_id, "orphaned",
                                    error="队列与历史均无明确结果，等待人工确认",
                                    finished_at=time.time())
        elif t.status == "muxing":
            out = t.mux_output or dub_output_name(t)
            if os.path.isfile(os.path.join(OUT_ROOT, out)):
                set_task_status(t.task_id, "succeeded", finished_at=time.time())
            else:
                set_task_status(t.task_id, "orphaned",
                                error="混流结果缺失，等待人工确认", finished_at=time.time())
    with QUEUE_CV:
        QUEUE_CV.notify_all()


class ComfyRejected(Exception):
    """ComfyUI 明确的 4xx 拒绝：确定未被接受，可以判 failed。"""

    def __init__(self, status, detail):
        self.status = status
        self.detail = detail
        super().__init__(f"HTTP {status}: {detail}")


class ComfyUncertain(Exception):
    """传输失败 / 5xx / 解析失败：无法确认 ComfyUI 是否接受，禁止自动重提。"""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def http_json(path, payload=None, timeout=120):
    url = COMFY + path
    if payload is None:
        req = urllib.request.Request(url)
    else:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        try:
            j = json.loads(body)
            detail = j.get("node_errors") or j.get("error") or body
        except Exception:
            detail = body
        detail = json.dumps(detail, ensure_ascii=False)[:1200]
        if 400 <= e.code < 500:
            raise ComfyRejected(e.code, detail)
        raise ComfyUncertain(f"HTTP {e.code}: {detail[:120]}")
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
        raise ComfyUncertain(f"{type(e).__name__}: {str(e)[:160]}")
    try:
        return json.loads(raw)
    except Exception as e:
        raise ComfyUncertain(f"响应解析失败: {type(e).__name__}")


def safe_resolve(root, rel, *, exts=None, allow_root=False, allow_dir=False):
    """把用户提供的相对标识解析为 root 内部的安全路径。

    安全语义（任一不满足即拒绝，不做"尽力而为"的降级）：
      1. 拒绝空字节、绝对路径、盘符相对路径（如 C:foo）
      2. 拒绝任何 `..` 分量（即使归一化后仍落在 root 内也不接受）
      3. 解引用符号链接后，目标必须仍在 root 之内
         —— 用 Path.is_relative_to 做路径包含判断，不用字符串前缀
      4. 目标必须存在；必须是普通文件（除非显式 allow_dir）

    参数：
      root        受信根目录（如 OUT_ROOT / 某个驱动素材目录）
      rel         用户传入的相对标识
      exts        允许的扩展名元组；None 表示不限制
      allow_root  rel 为空串时是否允许返回 root 本身（供"打开输出目录"使用）
      allow_dir   是否允许目标是目录

    返回：pathlib.Path（已 resolve 的绝对路径）
    """
    if rel is None:
        raise HTTPException(400, "缺少路径参数")

    # 保留原始字符串：不静默 strip，避免"校验的串"与"实际打开的串"不一致
    rel = str(rel)
    if "\x00" in rel:
        raise HTTPException(400, "非法路径")

    root_p = Path(root).resolve()

    if rel == "":
        if allow_root:
            return root_p
        raise HTTPException(400, "非法路径")

    # 首尾空白一律拒绝，不做自动修剪后继续访问
    if rel != rel.strip():
        raise HTTPException(400, "路径首尾不允许包含空白")

    # 绝对路径（含 \Windows、//server/share）与盘符相对路径（C:foo）一律拒绝
    if os.path.isabs(rel) or os.path.splitdrive(rel)[0]:
        raise HTTPException(400, "只接受相对路径")

    # 任何 `..` 分量一律拒绝
    if any(part == ".." for part in re.split(r"[\\/]+", rel)):
        raise HTTPException(400, "路径不允许包含上级引用")

    try:
        target = (root_p / rel).resolve()
    except (OSError, RuntimeError):
        # 符号链接循环、路径过长、非法字符等
        raise HTTPException(400, "路径无法解析")

    # 关键：路径包含关系判断（resolve 已解引用符号链接）
    if not target.is_relative_to(root_p):
        raise HTTPException(400, "路径越界")

    if not target.exists():
        raise HTTPException(404, "文件不存在")

    if target.is_dir():
        if allow_dir:
            return target
        raise HTTPException(400, "目标不是文件")

    if not target.is_file():
        raise HTTPException(400, "目标不是普通文件")

    if exts is not None and target.suffix.lower() not in exts:
        raise HTTPException(400, "文件类型不允许")

    return target


def object_info(force=False):
    if force or not _OI["data"] or time.time() - _OI["ts"] > 60:
        _OI["data"] = http_json("/object_info", timeout=120)
        _OI["ts"] = time.time()
    return _OI["data"]


LINK_TYPES = {"MODEL", "CLIP", "VAE", "IMAGE", "LATENT", "CONDITIONING", "BBOX_DETECTOR",
              "SEGM_DETECTOR", "UPSCALE_MODEL", "CLIP_VISION_OUTPUT", "SAM_MODEL",
              "DETAILER_HOOK", "SCHEDULER_FUNC", "MASK", "INTERPOLATION_STATES"}
CTRL = {"KSampler", "KSamplerAdvanced"}


def ui_to_api(wf, oi):
    nodes = {n["id"]: n for n in wf["nodes"]}
    api = {}
    for nid, n in nodes.items():
        t = n["type"]
        if t not in oi:
            raise HTTPException(500, f"节点类未安装: {t}")
        spec = oi[t]
        req = spec["input"]["required"]
        opt = spec.get("input", {}).get("optional", {})
        req_order = spec.get("input_order", {}).get("required", [])
        opt_order = spec.get("input_order", {}).get("optional", [])
        link_names = {i["name"]: i["link"] for i in n.get("inputs", [])}
        inputs = {}
        for name, lid in link_names.items():
            if lid is None:
                continue
            src = next(l for l in wf["links"] if l[0] == lid)
            inputs[name] = [str(src[1]), src[2]]
        wv = n.get("widgets_values")
        if isinstance(wv, dict):
            for k, v in wv.items():
                if k in req or k in opt:
                    inputs[k] = v
        elif isinstance(wv, list):
            vals = list(wv)
            ctrl_idx = {"KSampler": 1, "KSamplerAdvanced": 2}.get(t)
            if ctrl_idx is not None and len(vals) > ctrl_idx:
                del vals[ctrl_idx]  # control_after_generate，前端专用
            names = [x for x in req_order if x not in link_names]
            for name, val in zip(names, vals):
                inputs[name] = val
        api[str(nid)] = {"class_type": t, "inputs": inputs}
    return api


def vram_guard(threshold_gb=4.0):
    """提交前检查空闲显存；不足则卸载旧模型，避免切换大模型时拥堵。"""
    try:
        s = http_json("/system_stats", timeout=10)
        free = s["devices"][0]["vram_free"] / (1024 ** 3)
        if free < threshold_gb:
            http_json("/free", {"unload_models": True, "free_memory": True}, timeout=30)
            time.sleep(2)
            return {"freed": True, "free_before": round(free, 2)}
        return {"freed": False, "free_before": round(free, 2)}
    except Exception as e:
        # 读不到显存状态时不再跳过：保守卸载一次，避免跨模型切换拥堵
        try:
            http_json("/free", {"unload_models": True, "free_memory": True}, timeout=30)
            time.sleep(2)
            return {"freed": True, "free_before": None, "fallback": True,
                    "reason": str(e)[:80]}
        except Exception:
            return {"freed": False, "free_before": None, "fallback": True,
                    "reason": str(e)[:80]}


def probe_duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", path],
                       capture_output=True, text=True, timeout=30)
    return float(r.stdout.strip())


def monitor():
    """常驻线程：复用原 WS + /history 轮询，但按 prompt_id 路由到对应任务。"""
    last_poll = 0.0
    while True:
        ws = None
        try:
            ws = ComfyWS(path=f"/ws?clientId={CLIENT_ID}")
            while True:
                try:
                    raw = ws.recv()
                except socket.timeout:
                    if time.time() - last_poll > 2:
                        last_poll = time.time()
                        poll_active_tasks()
                    continue
                if not raw:
                    continue
                try:
                    process_event(json.loads(raw))
                except Exception:
                    continue
        except Exception:
            time.sleep(2)
        finally:
            if ws:
                try:
                    ws.close()
                except Exception:
                    pass
            time.sleep(2)


@app.on_event("startup")
def _startup():
    global STORE
    # 先建立真相源并重建索引；失败即 fail-closed，不退化纯内存运行
    try:
        STORE = TaskStore()
        STORE.init_schema()
        STORE.rebuild_indexes()
    except Exception as e:
        raise RuntimeError(f"TaskStore 初始化失败，禁止退化运行: {e}") from e
    # 先对账恢复，再启动 Worker 与 monitor
    recover_tasks()
    threading.Thread(target=worker_loop, daemon=True).start()
    threading.Thread(target=monitor, daemon=True).start()
    threading.Thread(target=reconcile_loop, daemon=True).start()


@app.get("/")
def index():
    return FileResponse(os.path.join(HERE, "index.html"))


@app.get("/api/meta")
def meta():
    loras = []
    if os.path.isdir(LORA_DIR):
        for root, _dirs, files in os.walk(LORA_DIR):
            for f in files:
                if f.lower().endswith(".safetensors"):
                    rel = os.path.relpath(os.path.join(root, f), LORA_DIR).replace("\\", "/")
                    loras.append(rel)
    loras.sort()
    try:
        combo = object_info()["UnetLoaderGGUF"]["input"]["required"]["unet_name"][0]
    except Exception:
        combo = []
    models = []
    for key, (hi, lo) in MODEL_PAIRS.items():
        if hi in combo and lo in combo:
            models.append({"id": key, "label": MODEL_LABELS[key], "high": hi, "low": lo})
    paradigms = [
        {"id": "t2v", "label": "文生视频", "enabled": True,
         "note": "无专用 T2V 模型，用 I2V 权重 + 空潜变量近似"},
        {"id": "i2v", "label": "图生视频", "enabled": True, "note": "单帧 + 自由运镜"},
        {"id": "flf", "label": "首尾帧", "enabled": True, "note": "循环或 A→B 过渡"},
        {"id": "animate", "label": "动作迁移", "enabled": True,
         "note": "Wan-Animate-2 端到端：参考图 + 驱动视频，464×816 / 33 帧 / 6 步"},
        {"id": "h3", "label": "H3 原声", "enabled": True,
         "note": "MiniMax H3 音画同步直出，自带音轨，4 步 Turbo"},
        {"id": "ref2v", "label": "主体参考", "enabled": True, "note": "MiniMax H3 Ref2V"},
    ]
    return {"loras": loras,
            "defaults": {"positive": DEFAULT_POS, "negative": DEFAULT_NEG, "motion": DEFAULT_MOTION},
            "models": models, "paradigms": paradigms, "output_root": OUT_ROOT}


@app.get("/api/keyframes")
def keyframes():
    items = []
    if os.path.isdir(KEY_DIR):
        for f in os.listdir(KEY_DIR):
            if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                p = os.path.join(KEY_DIR, f)
                items.append({"name": f, "rel": f"Keyframes/{f}",
                              "url": "/media/Keyframes/" + urllib.parse.quote(f),
                              "mtime": os.path.getmtime(p), "size": os.path.getsize(p)})
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items


@app.get("/api/videos")
def videos():
    items = []
    if os.path.isdir(OUT_ROOT):
        for f in os.listdir(OUT_ROOT):
            if f.lower().endswith(".mp4"):
                p = os.path.join(OUT_ROOT, f)
                items.append({"name": f, "url": "/media/" + urllib.parse.quote(f),
                              "mtime": os.path.getmtime(p), "size": os.path.getsize(p)})
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items


@app.get("/api/status")
def status():
    with _lock:
        s = dict(STATE)
    if s.get("started") and s["status"] == "running":
        s["elapsed"] = round(time.time() - s["started"], 1)
    return s


@app.get("/api/tasks")
def list_tasks_api(limit: int = 50, status: str | None = None):
    if STORE is None:
        raise HTTPException(503, "任务存储未就绪")
    items = STORE.list_tasks(limit=max(1, min(200, limit)), status=status)
    return {"items": [asdict(t) for t in items], "total": len(items)}


@app.get("/api/tasks/{task_id}")
def get_task_api(task_id: str):
    t = STORE.get(task_id) if STORE is not None else None
    if t is None:
        raise HTTPException(404, "任务不存在")
    return asdict(t)


@app.post("/api/tasks/{task_id}/cancel")
def cancel_task_api(task_id: str):
    return cancel_task(task_id)


class ResolveReq(BaseModel):
    resolution: str                 # succeeded | failed | canceled
    note: str = ""
    release_execution: bool = False  # 必须显式确认才解除执行占用


@app.post("/api/tasks/{task_id}/resolve-unknown")
def resolve_unknown(task_id: str, req: ResolveReq):
    """人工确认不确定任务；note 写入 error 字段留痕，可审计。"""
    t = STORE.get(task_id) if STORE is not None else None
    if t is None:
        raise HTTPException(404, "任务不存在")
    if t.status not in ("orphaned", "unknown_unreachable",
                        "submitting", "submitted", "running"):
        raise HTTPException(409, {"reason": "not_uncertain", "status": t.status})
    if req.resolution not in ("succeeded", "failed", "canceled"):
        raise HTTPException(400, "resolution 必须是 succeeded/failed/canceled")

    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    audit = f"[人工确认 {stamp}] {req.resolution}; note={req.note}"[:500]
    t = STORE.patch(task_id, force=True, status=req.resolution,
                    stage="人工确认", error=audit, finished_at=time.time())
    released = False
    if req.release_execution:
        released = STORE.release_exec(task_id)
        with _CLAIM_LOCK:
            _FINISH_CLAIMED.discard(task_id)
            _MUX_CLAIMED.discard(task_id)
    publish_legacy(t)
    notify_terminal()
    return {"task_id": task_id, "status": t.status,
            "execution_released": released, "audit": audit}


class KeyframeReq(BaseModel):
    prompt: str = DEFAULT_POS
    negative: str = DEFAULT_NEG
    lora: str = ""
    strength: float = 0.85
    checkpoint: str | None = None
    batch: int = 1
    seed: int | None = None
    steps: int = 28
    cfg: float = 5.5


@app.post("/api/keyframe")
def gen_keyframe(req: KeyframeReq):
    seed = req.seed if req.seed is not None else random.randint(1, 2**31 - 1)
    wf = json.load(open(WF_A, encoding="utf-8"))
    for n in wf["nodes"]:
        t, nid = n["type"], n["id"]
        if t == "CheckpointLoaderSimple" and req.checkpoint:
            n["widgets_values"] = [req.checkpoint]
        elif t == "LoraLoader" and nid == 2 and req.lora:
            n["widgets_values"] = [req.lora, req.strength, req.strength]
        elif t == "CLIPTextEncode" and nid == 4:
            n["widgets_values"] = [req.prompt]
        elif t == "CLIPTextEncode" and nid == 5:
            n["widgets_values"] = [req.negative]
        elif t == "EmptyLatentImage":
            n["widgets_values"] = [480, 832, max(1, min(8, req.batch))]
        elif t == "KSampler":
            wv = n["widgets_values"]
            wv[0], wv[2], wv[3] = seed, req.steps, req.cfg
        elif t == "FaceDetailer":
            wv = n["widgets_values"]
            if len(wv) > 3:
                wv[3] = seed
    api = ui_to_api(wf, object_info())
    return enqueue_task("keyframe", None, api, req.model_dump(),
                        workflow_id="WF_A", seed=seed)


I2I_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")


class I2IReq(BaseModel):
    image_rel: str                 # Keyframes/xxx.png 或 upload:xxx.png
    prompt: str = DEFAULT_POS
    negative: str = DEFAULT_NEG
    lora: str = ""
    strength: float = 0.85
    checkpoint: str | None = None
    seed: int | None = None
    steps: int = 8
    cfg: float = 5.5
    denoise: float = 0.45


@app.post("/api/img2img")
def gen_img2img(req: I2IReq):
    """SDXL 同底模 Img2Img：LoadImage → VAEEncode → KSampler(denoise) → FaceDetailer。

    与 WF_A 关键帧共用 Checkpoint / LoRA / 正负提示词 / 采样器 / 后处理，
    只把潜空间来源从 EmptyLatentImage 换成参考图编码。统一走 B2 单 Worker 队列。
    """
    seed = req.seed if req.seed is not None else random.randint(1, 2**31 - 1)
    den = min(max(float(req.denoise), 0.15), 0.85)
    # 参考图边界：只接受画廊图片或受控上传，防路径穿越
    rel = (req.image_rel or "").strip()
    if rel.startswith("upload:"):
        name = rel[7:]
        if not name or os.path.basename(name) != name:
            raise HTTPException(400, "非法的上传图片标识")
        if not os.path.isfile(os.path.join(INPUT_ROOT, name)):
            raise HTTPException(404, "上传图片不存在")
    else:
        if not rel:
            raise HTTPException(400, "缺少参考图片")
        safe_resolve(OUT_ROOT, rel, exts=I2I_IMG_EXTS)   # 越界/不存在由 safe_resolve 抛错
    api = json.load(open(TPL_I2I, encoding="utf-8"))
    ct, inp = image_node(rel)
    api["6"] = {"class_type": ct, "inputs": inp}
    if req.checkpoint:
        api["1"]["inputs"]["ckpt_name"] = req.checkpoint
    if req.lora:
        api["2"]["inputs"].update(lora_name=req.lora,
                                  strength_model=req.strength,
                                  strength_clip=req.strength)
    api["4"]["inputs"]["text"] = req.prompt
    api["5"]["inputs"]["text"] = req.negative
    api["7"]["inputs"].update(seed=seed, steps=req.steps, cfg=req.cfg, denoise=den)
    api["10"]["inputs"]["seed"] = seed
    params = dict(req.model_dump())
    params["denoise"] = den
    return enqueue_task("keyframe", "i2i", api, params,
                        workflow_id="keyframe_i2i", seed=seed)


ALIGN_LINE = ("For the target video, at 0.00 seconds into the target video, "
              "<Picture 1> (from [Shot 1]) is fully referenced.")
DEFAULT_SOUNDSCAPE = "Quiet room ambience, faint fabric rustle, soft breathing."
DEFAULT_MUSIC = "Gentle ambient piano with warm pad, slow tempo, unobtrusive."
NO_MUSIC_KEYS = ("无背景音乐", "无配乐", "无音乐", "no music", "no bgm")


def build_h3_prompt(visual, sound):
    """按 h3-prompt-skill.md 的 A 派三段式拼装：对齐句 + 画面 + 环境声 + 配乐。"""
    v = (visual or "").strip()
    if v.startswith("For the target video"):
        return v
    if "integrated_multimodal_description" not in v:
        v = "integrated_multimodal_description: [Shot 1] " + v
    parts = [ALIGN_LINE, "", v]
    if "overall_soundscape" not in v:
        s = (sound or "").strip()
        if s:
            parts += ["", "overall_soundscape: " + s]
            parts += ["", "non_diegetic_music: " + ("N/A" if any(k in s for k in NO_MUSIC_KEYS) else DEFAULT_MUSIC)]
        else:
            parts += ["", "overall_soundscape: " + DEFAULT_SOUNDSCAPE]
            parts += ["", "non_diegetic_music: " + DEFAULT_MUSIC]
    return "\n".join(parts)


def image_node(rel):
    """关键帧库图片走 LoadImageOutput，上传图片走 LoadImage"""
    if rel.startswith("upload:"):
        return "LoadImage", {"image": rel[7:]}
    return "LoadImageOutput", {"image": f"{rel} [output]"}


@app.post("/api/upload")
async def upload(request: Request, name: str):
    safe = os.path.basename(name).replace(" ", "_")
    ext = os.path.splitext(safe)[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".mov"):
        raise HTTPException(400, "不支持的文件类型")
    data = await request.body()
    if not data:
        raise HTTPException(400, "空文件")
    dst = os.path.join(INPUT_ROOT, safe)
    with open(dst, "wb") as f:
        f.write(data)
    kind = "video" if ext in (".mp4", ".webm", ".mov") else "image"
    return {"name": safe, "rel": "upload:" + safe, "kind": kind,
            "url": "/input/" + urllib.parse.quote(safe), "size": len(data)}


class VideoReq(BaseModel):
    paradigm: str = "flf"       # t2v | i2v | flf | animate | ref2v
    image_rel: str | None = None
    end_image_rel: str | None = None
    driving_video: str | None = None
    driver_name: str | None = None
    mode: str | None = None     # flf: loop | transition
    model: str = "q4"
    prompt: str = DEFAULT_MOTION
    negative: str = DEFAULT_NEG
    seed: int | None = None
    width: int = 480
    height: int = 832
    length: int = 49
    sound: str | None = None
    crop_x: int | None = None   # Animate：水平裁切起点；None = 默认居中
    crop_y: int = 0
    dry: bool = False


@app.post("/api/video")
def gen_video(req: VideoReq):
    seed = req.seed if req.seed is not None else random.randint(1, 2**31 - 1)
    p = req.paradigm
    if p == "animate":
        if not req.image_rel:
            raise HTTPException(400, "动作迁移需要角色参考图")
        drv = req.driving_video
        cx, cy = req.crop_x, req.crop_y
        src_w = src_h = 0
        if req.driver_name:
            src = find_driver(req.driver_name)
            if not src:
                raise HTTPException(404, "驱动素材不存在: " + req.driver_name)
            alias = "drive_" + hashlib.md5(req.driver_name.encode("utf-8")).hexdigest()[:8] + ".mp4"
            shutil.copy2(src, os.path.join(INPUT_ROOT, alias))
            drv = alias
            try:
                src_w, src_h = probe_wh(src)
                cx, cy = max(0, (src_w - CROP_W) // 2), max(0, (src_h - CROP_H) // 2)
            except Exception:
                pass
        elif drv and req.crop_x is not None:
            # 上传驱动：仅在显式给了 crop_x 时探尺寸，用于边界钳制
            try:
                src_w, src_h = probe_wh(os.path.join(INPUT_ROOT, drv))
            except Exception:
                pass
        # 显式 crop_x：按驱动视频真实宽度钳制到 [0, width-512]；未传则沿用上面的居中值
        if req.crop_x is not None:
            cx = min(max(req.crop_x, 0), src_w - CROP_W) if src_w >= CROP_W else max(req.crop_x, 0)
        if not drv:
            raise HTTPException(400, "动作迁移需要驱动视频（选内置素材或上传 MP4）")
        api = json.load(open(TPL_ANIMATE, encoding="utf-8"))
        ct, inp = image_node(req.image_rel)
        api["8"] = {"class_type": ct, "inputs": inp}
        api["10"]["inputs"]["video"] = drv
        api["10"]["inputs"]["frame_load_cap"] = req.length
        api["16"]["inputs"]["x"] = cx
        api["16"]["inputs"]["y"] = cy
        api["11"]["inputs"].update(width=req.width, height=req.height, length=req.length)
        api["6"]["inputs"]["text"] = req.prompt
        api["7"]["inputs"]["text"] = req.negative
        api["12"]["inputs"]["seed"] = seed
        if req.dry:
            return {"dry": True, "paradigm": p, "nodes": len(api),
                    "ref": api["8"], "drive": drv, "crop": [cx, cy],
                    "crop_node": dict(api["16"]["inputs"]),
                    "size": [req.width, req.height, req.length]}
        params = dict(req.model_dump())
        params.update(driver_name=req.driver_name, driving_video=drv, crop=[cx, cy])
        return enqueue_task("video", p, api, params,
                            workflow_id="animate_wan2", seed=seed)
    if p == "h3":
        if not req.image_rel:
            raise HTTPException(400, "H3 原声需要一张首帧")
        L = req.length
        if (L - 5) % 17:
            L = 5 + max(0, round((L - 5) / 17)) * 17
            L = max(22, L)
        api = json.load(open(TPL_H3, encoding="utf-8"))
        ct, inp = image_node(req.image_rel)
        api["200"] = {"class_type": ct, "inputs": inp}
        api["201"] = {"class_type": "ImageScale",
                      "inputs": {"image": ["200", 0], "upscale_method": "lanczos",
                                 "width": req.width, "height": req.height, "crop": "center"}}
        api["131"]["inputs"].update(prompt=build_h3_prompt(req.prompt, req.sound),
                                    width=req.width, height=req.height, length=L,
                                    first_frame=["201", 0])
        api["144"]["inputs"]["seed"] = seed
        if req.dry:
            return {"dry": True, "paradigm": p, "nodes": len(api),
                    "size": [req.width, req.height, L], "ref": api["200"]}
        params = dict(req.model_dump())
        params["length"] = L
        return enqueue_task("video", p, api, params,
                            workflow_id="h3_i2v_audio", seed=seed)
    if p in ("t2v", "ref2v"):
        tpl = os.path.join(TPL_DIR, "t2v_wan22.json" if p == "t2v" else "ref2v_h3.json")
        api = json.load(open(tpl, encoding="utf-8"))
        if p == "t2v":
            api["8"]["inputs"]["text"] = req.prompt
            api["9"]["inputs"]["text"] = req.negative
            api["10"]["inputs"].update(width=req.width, height=req.height, length=req.length)
            api["11"]["inputs"]["noise_seed"] = seed
        else:
            if not req.image_rel:
                raise HTTPException(400, "Ref2V 需要一张角色参考图")
            ct, inp = image_node(req.image_rel)
            api["5"] = {"class_type": ct, "inputs": inp}
            api["6"]["inputs"].update(prompt=req.prompt, width=req.width,
                                      height=req.height, length=req.length)
            api["6"]["inputs"]["ref_images"] = [["5", 0]]
            api["10"]["inputs"]["noise_seed"] = seed
        if req.dry:
            return {"dry": True, "paradigm": p, "nodes": len(api)}
        return enqueue_task("video", p, api, req.model_dump(),
                            workflow_id=("t2v_wan22" if p == "t2v" else "ref2v_h3"),
                            seed=seed)

    # i2v / flf 共用 B 工作流
    if not req.image_rel:
        raise HTTPException(400, "未选择关键帧")
    mode = "loop" if p == "i2v" else (req.mode or "loop")
    if p == "flf" and mode == "transition" and not req.end_image_rel:
        raise HTTPException(400, "双图过渡需要结束帧")
    wf = json.load(open(WF_B, encoding="utf-8"))
    ct, inp = image_node(req.image_rel)
    for n in wf["nodes"]:
        t, nid = n["type"], n["id"]
        if nid == 1 and t in ("LoadImageOutput", "LoadImage"):
            n["type"] = ct
            n["widgets_values"] = [inp["image"]]
        elif t == "CLIPTextEncode" and nid == 11:
            n["widgets_values"] = [req.prompt]
        elif t == "CLIPTextEncode" and nid == 12:
            n["widgets_values"] = [req.negative]
        elif t == "KSamplerAdvanced" and nid == 14:
            n["widgets_values"][1] = seed
    api = ui_to_api(wf, object_info())
    hi, lo = MODEL_PAIRS.get(req.model, MODEL_PAIRS["q4"])
    combo = object_info()["UnetLoaderGGUF"]["input"]["required"]["unet_name"][0]
    if hi not in combo or lo not in combo:
        hi, lo = MODEL_PAIRS["q4"]
    api["5"]["inputs"]["unet_name"] = hi
    api["6"]["inputs"]["unet_name"] = lo
    if p == "i2v" or mode == "loop":
        if p == "i2v":
            api["13"]["class_type"] = "WanImageToVideo"
            api["13"]["inputs"].pop("end_image", None)
    elif mode == "transition":
        ct2, inp2 = image_node(req.end_image_rel)
        api["20"] = {"class_type": ct2, "inputs": inp2}
        api["13"]["inputs"]["end_image"] = ["20", 0]
    if req.dry:
        return {"dry": True, "paradigm": p, "mode": mode, "unet": [hi, lo],
                "node13": api["13"], "node20": api.get("20")}
    params = dict(req.model_dump())
    params.update(mode=mode, model=req.model, unet=[hi, lo])
    return enqueue_task("video", p, api, params,
                        workflow_id="WF_B", seed=seed)


# ============================================================================
# B4-2：Qwen-Image-2.1 Base 指令编辑引擎
#
# 隔离边界：
#   * 自己的模板目录 templates/qwen21_instruction_edit/（workflow.json + workflow_tp.json）
#   * 自己的组件：UNET / VAE / TextEncoder 硬绑定在模板里，不进用户参数
#   * 自己的参数表：不继承 SDXL 的 denoise / checkpoint / lora / FaceDetailer
#   * 入队仍走 enqueue_task + B2 单 Worker，未新增任何提交通道
# 节点定位完全声明式（按 class_type + 角色标签），不出现任何写死节点 ID 的匹配逻辑。
# ============================================================================

class QwenBindingError(Exception):
    """模板/工作流绑定失败：节点无法唯一定位、类型不符或缺少输入字段。"""


QWEN_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
# 前端可改参数（由 /api/qwen_edit/meta 暴露给 UI）；sampler/scheduler 虽不在可编辑列表，
# 但仍是模板声明的合法参数，可经 API 显式覆盖，且必须通过节点 combo 校验。
QWEN_EDITABLE = ("instruction", "negative", "steps", "cfg", "seed")
QWEN_OPTIONAL_WIDGETS = ("sampler_name", "scheduler", "resolution")

# —— 模板读取缓存（只读、进程内；仅按文件路径缓存，不跨引擎共享参数）——
_TPL_CACHE = {}
_TPL_LOCK = threading.Lock()


def load_engine_template(workflow_path, tp_path):
    """读取并缓存一份引擎模板；返回 (workflow, spec)。"""
    with _TPL_LOCK:
        hit = _TPL_CACHE.get((workflow_path, tp_path))
        if hit is not None:
            return hit
        try:
            with open(workflow_path, encoding="utf-8") as f:
                wf = json.load(f)
            with open(tp_path, encoding="utf-8") as f:
                spec = json.load(f)
        except (OSError, ValueError) as e:
            raise QwenBindingError(f"模板读取失败: {type(e).__name__}: {e}") from e
        _TPL_CACHE[(workflow_path, tp_path)] = (wf, spec)
        return wf, spec


def _node_role(node):
    """角色标签取自模板的 _meta.title 前缀（「指令编辑采样·主」→「指令编辑采样」）。"""
    title = ((node.get("_meta") or {}).get("title") or "")
    return title.split("·")[0].split("|")[0].strip()


def resolve_role(workflow, decl):
    """按声明逐条定位唯一目标节点。

    decl 至少包含 class_type；可选 role_tag（角色标签）、require_inputs（必须有这些字段）。
    命中 0 个 → role_not_found；命中 >1 个且未用 role_tag 消歧 → role_ambiguous。
    """
    role = decl.get("role") or decl.get("class_type")
    ct = decl.get("class_type")
    if not ct:
        raise QwenBindingError(f"绑定声明缺少 class_type: {role}")
    hits = [nid for nid, n in workflow.items()
            if isinstance(n, dict) and n.get("class_type") == ct]
    if not hits:
        if decl.get("allow_absent"):
            # 别名形态声明：本模板工作流不含该节点，合法性由 apply_qwen_bindings 的替换校验保证
            return None, None
        raise QwenBindingError(f"role_not_found：工作流中不存在 class_type={ct}（角色 {role}）")
    tag = decl.get("role_tag")
    if tag:
        tagged = [nid for nid in hits if _node_role(workflow[nid]) == tag]
        if not tagged:
            raise QwenBindingError(
                f"role_not_found：class_type={ct} 中无角色标签「{tag}」（角色 {role}）")
        hits = tagged
    if len(hits) > 1:
        raise QwenBindingError(
            f"role_ambiguous：class_type={ct} 命中 {len(hits)} 个节点且未用角色标签消歧（角色 {role}）")
    nid = hits[0]
    node = workflow[nid]
    inputs = node.get("inputs") or {}
    for name in (decl.get("require_inputs") or []):
        if name not in inputs:
            raise QwenBindingError(f"missing_input：角色 {role} 的节点缺少字段 {name}")
    return nid, node


def resolve_bindings(workflow, spec):
    """把 spec['bindings'] + spec['wiring'] 解析成运行时映射；任一不满足即抛错。

    role 是宿主角色（有 wiring 指向它）；不带 wiring 的声明是**别名声明**，
    只用于登记同类节点的另一种形态（如 LoadImage 上传图），解析到同一节点即为自洽。
    """
    role_nid, nodes = {}, {}
    for decl in (spec.get("bindings") or []):
        nid, node = resolve_role(workflow, decl)
        role = decl.get("role")
        if not role:
            raise QwenBindingError("绑定声明缺少 role")
        if role in role_nid:
            raise QwenBindingError(f"role_duplicate：角色 {role} 重复声明")
        if nid is not None and workflow[nid].get("class_type") != decl["class_type"]:
            raise QwenBindingError(f"role_node_mismatch：角色 {role}")
        role_nid[role] = nid
        nodes[role] = node
    for comp_key, comp in (spec.get("components") or {}).items():
        if comp.get("node_role") not in role_nid:
            raise QwenBindingError(f"组件 {comp_key} 指向未声明的角色 {comp.get('node_role')}")
        if comp.get("input") not in (nodes[comp["node_role"]].get("inputs") or {}):
            raise QwenBindingError(
                f"missing_input：组件 {comp_key} 需要字段 {comp.get('input')}，"
                f"节点 {role_nid[comp['node_role']]} 不存在该字段")
    # 只有作为连线两端的角色才是「宿主角色」；别名声明不参与连线
    host_roles = set()
    for w in (spec.get("wiring") or []):
        host_roles.add(w.get("from"))
        host_roles.add(w.get("to"))
    for role in host_roles:
        if role_nid.get(role) is None:
            raise QwenBindingError(f"wiring 引用了未落位的角色: {role}")
    # 连线必须与模板中的实际连线完全一致（源节点 ID + 输出口 + 目标字段）
    for w in (spec.get("wiring") or []):
        src_role, dst_role = w.get("from"), w.get("to")
        want = [role_nid[src_role], int(w.get("output"))]
        have = (nodes[dst_role].get("inputs") or {}).get(w.get("input"))
        if have != want:
            raise QwenBindingError(
                f"wiring_mismatch：{dst_role}.{w.get('input')} 模板内为 {have}，声明要求 {want}")
    return role_nid


def check_components(spec, oi):
    """组件存在性：文件必须在盘上，且必须在 ComfyUI 对应 loader combo 中可选。"""
    missing = []
    for key, comp in (spec.get("components") or {}).items():
        f = comp.get("file")
        if not f:
            missing.append(f"{key}:file_unspecified")
            continue
        p = os.path.join(comp.get("dir") or "", f)
        if not comp.get("dir") or not os.path.isfile(p):
            missing.append(f"{key}:file_missing")
            continue
        cls, field = (comp.get("combo") or [None, None])
        try:
            combo = oi[cls]["input"]["required"][field][0]
        except Exception:
            missing.append(f"{key}:loader_unavailable")
            continue
        if f not in combo:
            missing.append(f"{key}:not_in_loader_combo")
    if missing:
        detail = ", ".join(missing)
        raise HTTPException(409, {"reason": "qwen_component_missing",
                                  "missing": missing,
                                  "detail": f"Qwen 组件校验失败（不做自动替换）：{detail}"})


def _qwen_param_specs(spec, with_optional=False):
    """取声明式参数表。默认只取前端可改项；with_optional 时并入模板声明的高级项。"""
    names = QWEN_EDITABLE + (QWEN_OPTIONAL_WIDGETS if with_optional else ())
    out = {}
    for name in names:
        p = (spec.get("params") or {}).get(name)
        if isinstance(p, dict):
            out[name] = p
    return out


def validate_qwen_params(spec, req_dict):
    """白名单 + 类型 + 范围校验；未知字段一律拒绝。返回规范化后的参数。

    校验集合覆盖模板声明的全部参数（含 sampler/scheduler/resolution），
    因此任何被接受的字段都会被写入工作流，不会被静默吞掉。
    """
    specs = _qwen_param_specs(spec, with_optional=True)
    declared = spec.get("params") or {}
    # image_rel 由 _qwen_input_image 单独校验（不是节点 widget），其余未声明的键一律拒绝
    unknown = sorted(set(req_dict) - set(declared))
    if unknown:
        raise HTTPException(400, {"reason": "qwen_param_not_allowed",
                                  "unknown": unknown,
                                  "detail": f"Qwen 引擎不接受参数: {', '.join(unknown)}"})
    clean = {}
    for name, p in specs.items():
        typ = p.get("type")
        val = req_dict.get(name)
        if typ == "text":
            s = "" if val is None else str(val)
            if not s.strip() and p.get("required"):
                raise HTTPException(400, {"reason": "qwen_instruction_empty",
                                          "detail": "编辑指令不能为空"})
            ml = int(p.get("max_len") or 0)
            if ml and len(s) > ml:
                raise HTTPException(400, {"reason": "qwen_param_out_of_range",
                                          "detail": f"{name} 超长（上限 {ml}）"})
            clean[name] = s
        elif typ == "int":
            if isinstance(val, bool) or (val is not None and not isinstance(val, int)):
                raise HTTPException(400, {"reason": "qwen_param_type",
                                          "detail": f"{name} 必须是整数"})
            if val is None:
                val = p.get("default")
            # 负值仅对声明了 -1 语义的字段（seed）合法：表示每次随机，由调用方生成
            if val < 0 and not p.get("random_if_negative"):
                raise HTTPException(400, {"reason": "qwen_param_out_of_range",
                                          "detail": f"{name}={val} < {p.get('min')}"})
            if val < 0:
                clean[name] = val
                continue
            if p.get("min") is not None and val < p["min"]:
                raise HTTPException(400, {"reason": "qwen_param_out_of_range",
                                          "detail": f"{name}={val} < {p['min']}"})
            if p.get("max") is not None and val > p["max"]:
                raise HTTPException(400, {"reason": "qwen_param_out_of_range",
                                          "detail": f"{name}={val} > {p['max']}"})
            clean[name] = int(val)
        elif typ == "float":
            if isinstance(val, bool) or (val is not None and not isinstance(val, (int, float))):
                raise HTTPException(400, {"reason": "qwen_param_type",
                                          "detail": f"{name} 必须是数值"})
            if val is None:
                val = p.get("default")
            if p.get("min") is not None and val < p["min"]:
                raise HTTPException(400, {"reason": "qwen_param_out_of_range",
                                          "detail": f"{name}={val} < {p['min']}"})
            if p.get("max") is not None and val > p["max"]:
                raise HTTPException(400, {"reason": "qwen_param_out_of_range",
                                          "detail": f"{name}={val} > {p['max']}"})
            clean[name] = float(val)
        elif typ == "enum":
            if val is None:
                val = p.get("default")
            clean[name] = str(val)
    return clean


def apply_qwen_bindings(workflow, spec, role_nid, values, oi, image_decl=None):
    """把参数值写入声明式绑定解析出的节点字段；sampler/scheduler 必须通过 combo 校验。

    image_decl 为空时，原图节点按模板里的固定声明（LoadImageOutput）落位；
    传入别名声明（LoadImage 上传图）时，图片节点整体替换为该声明，其余角色不变。
    """
    wf = json.loads(json.dumps(workflow))          # 深拷贝：绝不改模板缓存
    img_role = "input_image"
    if image_decl is not None:
        img_role = image_decl.get("role") or img_role
        if role_nid.get(img_role) is None:
            # 别名形态：只在内存里把原图角色指向同一个节点位置，并换成声明的节点类型
            base_role = next(r for r, nid in role_nid.items()
                             if nid is not None and img_role != r
                             and r.startswith("input_image"))
            role_nid = dict(role_nid)
            role_nid[img_role] = role_nid[base_role]
            wf[role_nid[img_role]] = {"class_type": image_decl["class_type"],
                                      "inputs": {image_decl["inputs"]["key"]: ""}}
    specs = _qwen_param_specs(spec, with_optional=True)
    for name, val in values.items():
        role = (specs.get(name) or {}).get("role")
        if not role:
            raise QwenBindingError(f"参数 {name} 未声明 role")
        target = None
        for decl in (spec.get("bindings") or []):
            if (decl.get("inputs") or {}).get(role) and role_nid.get(decl.get("role")) is not None:
                target = decl
                break
        if target is None:
            raise QwenBindingError(f"参数 {name} 的 role={role} 未绑定到任何节点")
        nid = role_nid[target["role"]]
        field = target["inputs"][role]
        node = wf[nid]
        if field not in (node.get("inputs") or {}):
            raise QwenBindingError(f"missing_input：节点 {nid} 无字段 {field}")
        if specs[name].get("type") == "enum":
            try:
                combo = oi[target["class_type"]]["input"]["required"][field][0]
            except Exception:
                raise QwenBindingError(f"节点类型 {target['class_type']} 不可用，无法校验 {field}")
            if val not in combo:
                raise HTTPException(400, {"reason": "qwen_param_out_of_range",
                                          "detail": f"{name}={val} 不在节点可选值内"})
        node["inputs"][field] = val
    return wf, role_nid


def qwen_stage_map(spec, role_nid):
    """把「角色 → 中文阶段名」解析成「节点 ID → 阶段名」，用于既有 WS 进度显示。"""
    stage_roles = {"input_image": "读取原图", "input_image_upload": "读取原图",
                   "components_loader": "加载 Qwen2.1 组件",
                   "instruction_encoder": "编辑指令编码", "sampler": "指令编辑采样",
                   "decode": "VAE 解码", "save": "保存图片"}
    return {role_nid[r]: label for r, label in stage_roles.items()
            if role_nid.get(r) is not None}


class QwenEditReq(BaseModel):
    """Qwen 指令编辑请求。字段与 templates/qwen21_instruction_edit/workflow_tp.json 一一对应。"""
    image_rel: str = ""
    instruction: str = ""
    negative: str = ""
    seed: int | None = None
    steps: int | None = None
    cfg: float | None = None
    model_config = {"extra": "allow"}     # 交给 validate_qwen_params 做显式白名单拒绝


class QwenProbeReq(BaseModel):
    """零 GPU 组装自检：只返回将提交的 API 工作流，不入队。"""
    image_rel: str = ""
    instruction: str = ""
    negative: str = ""
    seed: int | None = None
    steps: int | None = None
    cfg: float | None = None
    model_config = {"extra": "allow"}


def _qwen_input_image(rel):
    """校验原图存在性与格式；返回 (image_rel, 绝对路径)。不做任何生成。"""
    rel = (rel or "").strip()
    if not rel:
        raise HTTPException(400, {"reason": "qwen_image_required", "detail": "缺少编辑原图"})
    if rel.startswith("upload:"):
        name = rel[7:]
        if not name or os.path.basename(name) != name:
            raise HTTPException(400, {"reason": "qwen_image_invalid",
                                      "detail": "非法的上传图片标识"})
        p = os.path.join(INPUT_ROOT, name)
        if not os.path.isfile(p):
            raise HTTPException(404, {"reason": "qwen_image_not_found", "detail": "上传图片不存在"})
        if os.path.splitext(name)[1].lower() not in QWEN_IMG_EXTS:
            raise HTTPException(400, {"reason": "qwen_image_bad_format",
                                      "detail": "原图格式不支持（仅 png/jpg/jpeg/webp）"})
        return rel, p
    p = safe_resolve(OUT_ROOT, rel, exts=QWEN_IMG_EXTS)   # 越界/不存在/类型不符由 safe_resolve 拒绝
    return rel, str(p)


def build_qwen_workflow(payload, oi=None):
    """组装 Qwen 指令编辑 API 工作流（纯内存、零 GPU）。供 /api/qwen_edit 与 probe 共用。"""
    oi = oi if oi is not None else object_info()
    wf, spec = load_engine_template(TPL_QWEN_WF, TPL_QWEN_TP)
    role_nid = resolve_bindings(wf, spec)
    check_components(spec, oi)

    decl = next(d for d in spec["bindings"] if d.get("role") == "input_image")
    aliases = {d["class_type"]: d for d in spec["bindings"]
               if d.get("role", "").startswith("input_image")}
    rel, abs_path = _qwen_input_image(payload.get("image_rel"))
    ct, inp = image_node(rel)
    if ct not in aliases:
        raise HTTPException(400, {"reason": "qwen_image_loader_mismatch",
                                  "detail": f"图片节点类型 {ct} 未在模板声明 "
                                            f"{sorted(aliases)}"})
    img_decl = None if ct == decl["class_type"] else aliases[ct]
    clean = validate_qwen_params(spec, payload)
    if clean.get("seed") is None or clean.get("seed") < 0:
        clean["seed"] = random.randint(0, 2**31 - 1)

    api, role_nid = apply_qwen_bindings(wf, spec, role_nid, clean, oi, img_decl)
    img_role = (img_decl or decl).get("role")
    # 原图节点写入实际图片标识（画廊图 `sub/name.png [output]` / 上传图 `name.png`）
    api[role_nid[img_role]] = {"class_type": ct, "inputs": inp}
    # 输出前缀由模板固定，防止客户端改写输出路径
    out = spec.get("output") or {}
    api[role_nid["save"]]["inputs"]["filename_prefix"] = out["filename_prefix"]

    # 组装后完整性复核：所有必需绑定均已落位（别名声明按是否启用分别复核）
    for decl2 in spec["bindings"]:
        role2 = decl2["role"]
        if role2.startswith("input_image") and role2 != img_role:
            continue
        nid = role_nid[role2]
        inputs = api[nid].get("inputs") or {}
        for f in (decl2.get("require_inputs") or []):
            if f not in inputs:
                raise QwenBindingError(f"post_check：角色 {role2} 缺少 {f}")
    # 组装后完整性复核：每个被接受的参数都必须真的落到节点字段上（不接受静默丢弃）
    sampler_in = api[role_nid["sampler"]]["inputs"]
    enc_in = api[role_nid["instruction_encoder"]]["inputs"]
    field_of = {"instruction": "prompt", "negative": "negative_prompt"}
    for name in _qwen_param_specs(spec, with_optional=True):
        if name not in clean:
            raise QwenBindingError(f"post_check：参数 {name} 未写入")
        field = field_of.get(name, name)
        holder = sampler_in if field in sampler_in else enc_in
        if field not in holder:
            raise QwenBindingError(f"post_check：参数 {name} 未落位到任何节点字段")
        if holder[field] != clean[name]:
            raise QwenBindingError(
                f"post_check：参数 {name} 未生效（期望 {clean[name]!r} 实际 {holder[field]!r}）")
    return {"api": api, "spec": spec, "role_nid": role_nid, "params": clean,
            "image_rel": rel, "image_abs": abs_path, "image_role": img_role}


@app.get("/api/qwen_edit/meta")
def qwen_edit_meta():
    """Qwen 引擎元信息：独立默认参数、组件、LoRA 候选（按引擎过滤）、可用性。零 GPU。"""
    try:
        wf, spec = load_engine_template(TPL_QWEN_WF, TPL_QWEN_TP)
        role_nid = resolve_bindings(wf, spec)
        bind_error = None
    except QwenBindingError as e:
        spec, role_nid, bind_error = {}, {}, str(e)
    comps, comp_error = {}, None
    if spec:
        try:
            oi = object_info()
            check_components(spec, oi)
            comps = {k: v.get("file") for k, v in spec["components"].items()}
        except HTTPException as e:
            comp_error = e.detail
        except Exception as e:
            comp_error = f"{type(e).__name__}: {str(e)[:120]}"
    lora = spec.get("lora") or {}
    cands = []
    for name in (lora.get("qwen_candidates") or []):
        p = os.path.join(LORA_DIR, name)
        if os.path.isfile(p):
            cands.append(name)
    return {
        "engine": spec.get("engine", "qwen21_instruction_edit"),
        "label": spec.get("engine_label", "Qwen2.1 指令编辑"),
        "family": spec.get("family"),
        "base_model": spec.get("base_model"),
        "defaults": spec.get("ui_defaults", {}),
        "param_specs": _qwen_param_specs(spec),
        "editable": list(QWEN_EDITABLE),
        "width_height_note": spec.get("width_height_note", ""),
        "components": comps,
        "components_ok": comp_error is None,
        "components_error": comp_error,
        "bindings_ok": bind_error is None,
        "bindings_error": bind_error,
        "qwen_loras": cands,
        "lora_supported": bool(lora.get("supported")),
        "lora_reason": lora.get("reason", ""),
        "lora_excluded_missing": lora.get("excluded_missing", []),
        "image_exts": list(QWEN_IMG_EXTS),
    }


@app.post("/api/qwen_edit/probe")
def qwen_edit_probe(req: QwenProbeReq):
    """零 GPU 组装自检：返回将提交的 API 工作流与绑定结果，绝不入队、绝不提交 ComfyUI。"""
    payload = {k: v for k, v in req.model_dump().items() if v is not None and v != ""}
    built = build_qwen_workflow(payload)
    return {"dry": True, "engine": built["spec"]["engine"],
            "role_nodes": built["role_nid"], "params": built["params"],
            "image_rel": built["image_rel"], "api": built["api"]}


@app.post("/api/qwen_edit")
def qwen_edit(req: QwenEditReq):
    """Qwen-Image-2.1 Base 指令编辑：原图 + 自然语言指令 → 新图。统一走 B2 单 Worker 队列。"""
    payload = {k: v for k, v in req.model_dump().items() if v is not None and v != ""}
    built = build_qwen_workflow(payload)
    params = dict(built["params"])
    params["image_rel"] = built["image_rel"]
    params["engine"] = built["spec"]["engine"]
    params["components"] = {k: v.get("file") for k, v in built["spec"]["components"].items()}
    with _QWEN_LOCK:
        STAGES_QWEN.clear()
        STAGES_QWEN.update(qwen_stage_map(built["spec"], built["role_nid"]))
    return enqueue_task("keyframe", "qwen_edit", built["api"], params,
                        workflow_id=built["spec"]["engine"], seed=built["params"]["seed"])

_QWEN_LOCK = threading.Lock()


# ============================================================================
# B4-UI：Skill 提示词助手（POST /api/prompt/assist）
#
# 隔离边界：
#   * 纯文本处理：不加载任何图像模型、不访问 ComfyUI、不调用 enqueue_task
#   * 六个工作流各自独立的离线 Skill 规则模板（确定性、轻量）
#   * 外部文本 LLM 仅在 B2 空闲且配置存在时可选启用；失败一律离线回退
#   * Ollama 仅在显式确认 CPU-only（环境变量）时才调用，且带 num_gpu=0
#   * ref_image 只做本地安全路径校验与存在性确认，绝不上传外部服务
# ============================================================================

ASSIST_WORKFLOWS = ("sdxl_t2i", "sdxl_i2i", "qwen_edit", "wan_loop", "h3_audio", "animate")
ASSIST_PROVIDERS = ("auto", "offline", "openai", "ollama")
ASSIST_MAX_INPUT = 2000          # 用户意图长度上限（字符）
ASSIST_MAX_REF = 500             # 参考图引用长度上限
ASSIST_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
ASSIST_HTTP_TIMEOUT = 20         # 外部 LLM 请求超时（秒）

# ---- 离线 Skill 的确定性关键词映射（中文意图 → 标签 / 短语）----
# 只翻译命中的词；未命中不编造，回退到该工作流的既有默认模板。
_ASSIST_TAGS = {
    "subject": [
        (("少女", "女孩", "女生", "妹子"), "1girl"),
        (("少年", "男孩", "男生"), "1boy"),
        (("双人", "两个人", "两人"), "multiple girls"),
        (("精灵",), "elf, pointy ears"),
        (("猫耳",), "cat ears"),
        (("银发", "白发", "银白"), "silver hair"),
        (("金发",), "blonde hair"),
        (("黑发",), "black hair"),
        (("粉发",), "pink hair"),
        (("蓝发",), "blue hair"),
        (("长发",), "long hair"),
        (("短发",), "short hair"),
        (("双马尾",), "twintails"),
        (("马尾",), "ponytail"),
    ],
    "expression": [
        (("微笑", "笑容", "温柔的笑"), "smile, gentle smile"),
        (("大笑", "开心"), "laughing, happy"),
        (("害羞", "脸红"), "blush, shy"),
        (("严肃", "冷峻"), "serious, expressionless"),
        (("眨眼",), "one eye closed, wink"),
        (("流泪", "哭"), "tears, crying"),
    ],
    "outfit": [
        (("连衣裙", "裙子", "短裙"), "dress"),
        (("超短裙", "迷你裙"), "miniskirt"),
        (("吊带",), "camisole, spaghetti strap"),
        (("丝质", "丝绸", "缎面"), "silk, satin"),
        (("白色", "白裙"), "white dress"),
        (("粉色",), "pink clothes"),
        (("薄荷绿",), "mint green clothes"),
        (("柠檬黄",), "yellow clothes"),
        (("水手服", "校服"), "serafuku, school uniform"),
        (("礼服", "晚礼服"), "evening gown"),
        (("泳装", "比基尼"), "swimsuit, bikini"),
        (("和服", "浴衣"), "kimono, yukata"),
        (("外套", "夹克"), "jacket"),
        (("毛衣",), "sweater"),
        (("蕾丝",), "lace trim"),
        (("过膝袜",), "thighhighs"),
    ],
    "action": [
        (("回眸", "回头", "侧身"), "looking back, turned body"),
        (("挥手", "招手"), "waving"),
        (("抬手", "手放在胸前"), "hand on own chest"),
        (("奔跑", "跑步"), "running"),
        (("跳跃",), "jumping"),
        (("坐",), "sitting"),
        (("躺",), "lying"),
        (("跳舞", "舞蹈"), "dancing"),
        (("撩头发", "拨头发"), "hand in own hair"),
        (("托腮",), "hand on own cheek"),
    ],
    "scene": [
        (("庭院", "花园"), "garden, outdoors"),
        (("海滩", "海边", "沙滩"), "beach, ocean"),
        (("森林", "树林"), "forest, trees"),
        (("城市", "街道", "街头"), "city, street"),
        (("夜景", "夜晚"), "night, city lights"),
        (("樱花",), "cherry blossoms"),
        (("雪", "雪景"), "snow, snowing"),
        (("雨", "雨中"), "rain"),
        (("室内", "房间"), "indoors, room"),
        (("窗边",), "window, sunlight"),
        (("舞台",), "stage, spotlight"),
        (("星空", "宇宙"), "starry sky, space"),
        (("纯色背景", "干净背景"), "simple background, clean background"),
    ],
    "composition": [
        (("特写", "脸部特写"), "close-up, face focus"),
        (("半身", "胸像"), "upper body, portrait"),
        (("全身",), "full body"),
        (("俯视", "俯拍"), "from above"),
        (("仰视", "仰拍"), "from below"),
        (("侧面",), "profile"),
        (("背影",), "from behind"),
        (("竖屏", "竖构图"), "vertical, portrait orientation"),
    ],
    "lighting": [
        (("柔光", "柔和光"), "soft lighting"),
        (("逆光", "轮廓光"), "backlighting, rim light"),
        (("晨光", "清晨", "日出"), "morning light, sunrise"),
        (("夕阳", "黄昏"), "sunset, golden hour"),
        (("霓虹",), "neon lights"),
        (("月光",), "moonlight"),
        (("影棚", "棚拍"), "studio lighting"),
    ],
}
_ASSIST_TAG_ORDER = ("subject", "expression", "outfit", "action", "scene",
                     "composition", "lighting")

# Wan / H3 共用的动作短语映射（中文 → 英文动作描述）
_ASSIST_MOTION = [
    (("呼吸", "起伏"), "subtle breathing, gentle chest rise and fall"),
    (("头发", "发丝", "飘动"), "gentle hair swaying in a light breeze"),
    (("眨眼",), "natural slow blinking"),
    (("微笑", "笑容"), "a soft smile gradually forming"),
    (("转身", "回眸", "回头"), "slowly turning the head to look back"),
    (("挥手", "招手"), "waving one hand gently"),
    (("裙摆", "衣摆"), "skirt hem fluttering softly"),
    (("波浪", "海浪", "水面"), "slow rolling waves on the water surface"),
    (("云", "云层"), "clouds drifting slowly across the sky"),
    (("雨", "雨滴"), "rain falling steadily, small splashes"),
    (("雪", "雪花"), "snowflakes drifting down slowly"),
    (("樱花", "花瓣", "落叶"), "petals falling and swirling gently"),
    (("火焰", "烛光"), "flame flickering softly"),
    (("跳舞", "舞蹈"), "rhythmic dancing with smooth body flow"),
    (("走路", "行走", "奔跑"), "steady walking motion with natural weight shift"),
]
_ASSIST_CAMERA = [
    (("推镜", "推进", "拉近"), "slow gentle camera push-in"),
    (("拉远", "拉镜"), "slow gentle camera pull-back"),
    (("环绕", "旋转镜头"), "slow orbiting camera around the subject"),
    (("平移", "横移"), "slow lateral camera pan"),
    (("静止", "固定镜头", "锁定"), "locked static camera"),
]
# H3 声音映射（中文 → 中文声音描述，写入 overall_soundscape 语境）
_ASSIST_SOUND = [
    (("雨",), "细密的雨声与轻微雨滴溅落声"),
    (("风",), "柔和的风声与衣物随风摩擦声"),
    (("海浪", "海边", "波浪"), "缓慢的海浪拍岸声"),
    (("呼吸",), "细腻平稳的呼吸声"),
    (("心跳",), "清晰而克制的心跳声"),
    (("脚步",), "轻缓的脚步声"),
    (("森林", "鸟"), "林间环境音与远处鸟鸣"),
    (("城市", "街道"), "远处城市环境底噪"),
    (("室内", "房间"), "安静室内环境音"),
    (("衣物", "摩擦", "裙摆"), "细微的衣物摩擦声"),
]
_ASSIST_SPEECH_KEYS = ("说话", "讲话", "台词", "对白", "口型", "说出", "念出")
_ASSIST_MUSIC_KEYS = ("音乐", "配乐", "bgm", "钢琴", "旋律")


def _assist_match(text, table):
    """按声明顺序做确定性关键词命中；返回去重后的短语列表。"""
    hits, seen = [], set()
    for keys, phrase in table:
        if any(k in text for k in keys) and phrase not in seen:
            seen.add(phrase)
            hits.append(phrase)
    return hits


def _assist_character_triggers(text):
    """角色触发词只来自项目真实预设配置（/api/presets）且用户点名时才加入。"""
    low = text.lower()
    out = []
    try:
        for p in presets():
            names = [p.get("id", ""), p.get("label", "")]
            if not any(n and n.lower() in low for n in names):
                continue
            m = re.search(r"[A-Za-z0-9_]+ \\\(creator:[A-Za-z0-9_]+\\\)",
                          p.get("positive", ""))
            if m and m.group(0) not in out:
                out.append(m.group(0))
    except Exception:
        pass
    return out


def _assist_tags_by_category(text):
    cats = {}
    for cat in _ASSIST_TAG_ORDER:
        hits = _assist_match(text, _ASSIST_TAGS[cat])
        if hits:
            cats[cat] = hits
    return cats


def _assist_skill_sdxl_t2i(text, ctx):
    """A. Danbooru 动漫标签 Skill：质量 → 角色触发 → 主体/动作/服饰/场景/构图/光照。"""
    cats = _assist_tags_by_category(text)
    parts = ["masterpiece", "best quality", "absurdres", "2.5d style",
             "semi-realistic anime"]
    triggers = _assist_character_triggers(text)
    parts += triggers
    if "subject" not in cats:
        parts += ["1girl", "solo"]          # 与既有 DEFAULT_POS 主体基线一致
    for cat in _ASSIST_TAG_ORDER:
        parts += cats.get(cat, [])
    if "lighting" not in cats:
        parts += ["soft lighting", "rim light"]
    if "composition" not in cats:
        parts += ["upper body", "looking at viewer"]
    parts += ["detailed eyes", "depth of field"]
    # 去重保序
    seen, pos = set(), []
    for t in parts:
        for piece in t.split(", "):
            if piece not in seen:
                seen.add(piece)
                pos.append(piece)
    notes = "离线 Danbooru 标签模板：按主体/表情/服饰/动作/场景/构图/光照组织。"
    if triggers:
        notes += "角色触发词来自项目预设且用户已点名。"
    else:
        notes += "未点名任何已配置角色，未添加角色触发词。"
    if not cats:
        notes += "意图未命中关键词映射，使用默认主体与光照基线。"
    return {"positive_prompt": ", ".join(pos), "negative_prompt": DEFAULT_NEG,
            "notes": notes}


def _assist_skill_sdxl_i2i(text, ctx):
    """B. 重绘 Skill：local 只聚焦目标元素，global 允许整体调整；不改生成参数。"""
    scope = ctx.get("edit_scope") or "global"
    cats = _assist_tags_by_category(text)
    parts = ["masterpiece", "best quality", "absurdres", "2.5d style",
             "semi-realistic anime"]
    triggers = _assist_character_triggers(text)
    parts += triggers
    for cat in _ASSIST_TAG_ORDER:
        parts += cats.get(cat, [])
    if scope == "local":
        parts += ["detailed eyes", "soft lighting"]
        notes = ("局部改动策略：提示词只聚焦本次要修改的目标元素，"
                 "其余画面依赖低 denoise 与原图保持一致。"
                 "这是提示词表达策略，不是像素级遮罩 Inpainting；"
                 "本接口不会修改 denoise 等任何 SDXL 生成参数。")
    else:
        if "lighting" not in cats:
            parts += ["soft lighting", "rim light"]
        parts += ["detailed eyes", "depth of field"]
        notes = ("整体调整策略：允许更大范围重绘，仍保留角色身份特征。"
                 "这是提示词表达策略，不是像素级遮罩 Inpainting；"
                 "本接口不会修改 denoise 等任何 SDXL 生成参数。")
    if not cats:
        notes += "意图未命中关键词映射，仅输出质量基线，请人工补充目标描述。"
    seen, pos = set(), []
    for t in parts:
        for piece in t.split(", "):
            if piece not in seen:
                seen.add(piece)
                pos.append(piece)
    return {"positive_prompt": ", ".join(pos), "negative_prompt": DEFAULT_NEG,
            "notes": notes, "edit_scope": scope}


def _assist_skill_qwen_edit(text, ctx):
    """C. 自然语言指令 Skill：目标修改 → 期望效果 → 必须保留 → 无关约束。"""
    intent = text.strip().rstrip("。.")
    keep = "人物身份、发型、服装、整体画风与画面构图"
    instr = (f"将画面按以下意图修改：{intent}。"
             f"期望效果：修改自然、与原作光影和质感融合，不露出编辑痕迹。"
             f"必须保留：{keep}尽可能完全一致。"
             f"其他约束：不要改变与本次修改无关的任何细节，"
             f"不要新增人物或物体，不要改变画面长宽比。")
    return {"edit_instruction": instr,
            "notes": "Qwen 自然语言指令四段式：目标/效果/保留/约束。"
                     "不使用 SDXL 负面提示词与 denoise 参数。"}


def _assist_motion_phrases(text):
    return _assist_match(text, _ASSIST_MOTION)


def _assist_camera_phrase(text):
    hits = _assist_match(text, _ASSIST_CAMERA)
    return hits[0] if hits else "locked static camera"


def _assist_skill_wan_loop(text, ctx):
    """D. 无缝循环视频 Skill：动作幅度/节奏 + 首尾一致 + 无接缝。"""
    motions = _assist_motion_phrases(text)
    cam = _assist_camera_phrase(text)
    if motions:
        body = ", ".join(motions)
        notes = "离线循环模板：动作来自意图关键词映射。"
    else:
        body = ("smooth rhythmic motion, subtle breathing, gentle hair swaying, "
                "blinking eyes, soft body bounce")
        notes = "意图未命中动作关键词，使用默认循环动作基线（DEFAULT_MOTION）。"
    vp = (f"{body}, gentle and limited motion amplitude, steady looping rhythm, "
          f"{cam}, consistent character face and outfit, "
          f"first and last frames in identical state, seamless loop, "
          f"no scene cuts, no abrupt transitions, high quality anime animation")
    notes += "强调首尾状态一致与循环接缝平滑；摄像机默认锁定，除非意图点名运镜。"
    return {"video_prompt": vp, "notes": notes}


def _assist_skill_h3_audio(text, ctx):
    """E. 竖屏原声视频 Skill：画面 + 原生声音；不无故加音乐/旁白/角色。"""
    motions = _assist_motion_phrases(text)
    cam = _assist_camera_phrase(text)
    speech = any(k in text for k in _ASSIST_SPEECH_KEYS)
    low = text.lower()
    music = any(k in low for k in _ASSIST_MUSIC_KEYS)
    # 显式否定优先：用户写「无背景音乐/无配乐/no music」时绝不加配乐
    no_music = any(k in low for k in NO_MUSIC_KEYS)
    if no_music:
        music = False
    body = ", ".join(motions) if motions else (
        "subtle breathing, gentle hair swaying, natural small body movements")
    vp = (f"vertical 9:16 portrait framing, {body}, {cam}, "
          f"consistent character identity and outfit, natural physical motion, "
          f"no scene cuts, no extra characters")
    if speech:
        vp += ", clear lip sync matching the spoken line"
    sounds = _assist_match(text, _ASSIST_SOUND)
    if not sounds:
        sounds = ["安静室内环境音", "细微的衣物摩擦声与柔和呼吸声"]
    ap = "、".join(sounds)
    if speech:
        ap += "，人物按意图开口说话，口型与语音内容一致"
    if music:
        ap += "，按用户要求加入轻柔配乐"
        notes_music = "用户明确要求音乐，已加入配乐描述。"
    else:
        ap += "，无背景音乐，无旁白"
        notes_music = ("用户显式排除背景音乐，已遵从未加入。" if no_music
                       else "未要求音乐/旁白，已显式排除。")
    notes = ("竖屏原声模板：画面强调竖构图与物理动态；声音只含环境音/物理音效。"
             + notes_music)
    if not motions:
        notes += "动作未命中关键词，使用默认微动作基线。"
    return {"video_prompt": vp, "audio_prompt": ap, "notes": notes}


def _assist_skill_animate(text, ctx):
    """F. 动作迁移 Skill：外观一致 + 动作来自驱动视频 + 关节/物理连续性。"""
    cats = _assist_tags_by_category(text)
    appearance = []
    for cat in ("subject", "outfit", "scene"):
        appearance += cats.get(cat, [])
    app_txt = ", ".join(appearance) if appearance else (
        "the same character as in the reference image")
    vp = (f"{app_txt}, character appearance strictly consistent with the reference image, "
          f"motion transferred from the driving video, natural joint continuity, "
          f"believable weight shift and inertia, stable locked camera, "
          f"no extra limbs, no unrelated movement, high quality anime animation")
    notes = ("动作迁移模板：动作完全由驱动视频决定，提示词只描述参考图人物与背景外观，"
             "不新编动作；不改变 crop_x 等任何 Animate 工作流参数。")
    return {"video_prompt": vp, "notes": notes}


_ASSIST_SKILLS = {
    "sdxl_t2i": _assist_skill_sdxl_t2i,
    "sdxl_i2i": _assist_skill_sdxl_i2i,
    "qwen_edit": _assist_skill_qwen_edit,
    "wan_loop": _assist_skill_wan_loop,
    "h3_audio": _assist_skill_h3_audio,
    "animate": _assist_skill_animate,
}
# 各工作流响应中必须非空的字段（外部 LLM 结果也按此校验）
_ASSIST_REQUIRED = {
    "sdxl_t2i": ("positive_prompt", "negative_prompt"),
    "sdxl_i2i": ("positive_prompt", "negative_prompt"),
    "qwen_edit": ("edit_instruction",),
    "wan_loop": ("video_prompt",),
    "h3_audio": ("video_prompt", "audio_prompt"),
    "animate": ("video_prompt",),
}
_ASSIST_FIELDS = ("positive_prompt", "negative_prompt", "edit_instruction",
                  "video_prompt", "audio_prompt")


def _assist_offline(wf, text, ctx):
    out = {"workflow_type": wf, "provider": "offline", "fallback": True}
    for f in _ASSIST_FIELDS:
        out[f] = None
    out.update(_ASSIST_SKILLS[wf](text, ctx))
    return out


def _assist_b2_idle():
    """只读确认 B2 空闲：无执行占用且无活动任务。读不到一律视为非空闲。"""
    if STORE is None:
        return False
    try:
        if STORE.exec_owner():
            return False
        rows = STORE.list_tasks(limit=200)
        return not any(t.status in ACTIVE_STATES for t in rows)
    except Exception:
        return False


def _assist_llm_system_prompt(wf):
    rules = {
        "sdxl_t2i": ("生成 Danbooru 风格动漫标签：positive_prompt 按质量/主体/动作/服饰/"
                     "场景/构图/光照组织，negative_prompt 用规范负面标签。"
                     "角色触发词只能来自用户输入，不得编造。"),
        "sdxl_i2i": ("生成重绘提示词 positive_prompt/negative_prompt（Danbooru 标签）。"
                     "edit_scope=local 时只聚焦目标元素、其余尽量不变；"
                     "global 时允许整体调整。不得修改任何生成参数。"),
        "qwen_edit": ("生成中文自然语言编辑指令 edit_instruction，四段结构："
                      "目标修改/期望效果/必须保留（人物身份、发型、服装、画风、构图）/"
                      "无关部分约束。不得混入 SDXL 负面提示词或 denoise。"),
        "wan_loop": ("生成英文 video_prompt：主要动作、幅度、循环节奏、摄像机运动、"
                     "首尾状态一致、无场景跳变、循环接缝平滑。"),
        "h3_audio": ("生成英文 video_prompt（竖屏构图、人物与环境动作、镜头运动）"
                     "与中文 audio_prompt（原生环境音/物理音效）。"
                     "只有用户明确要求讲话才写口型与语音；不得无故加音乐、旁白或额外角色。"),
        "animate": ("生成英文 video_prompt：只描述参考图人物与背景外观，动作由驱动视频决定；"
                    "强调关节连续性、重心惯性、镜头稳定、外观一致、无多余肢体。"),
    }
    return ("你是 AI Studio 的提示词助手。工作流：" + wf + "。" + rules[wf] +
            " 只输出一个 JSON 对象，字段为该工作流适用字段（字符串），不要输出其他文字。")


def _assist_parse_llm_json(content, wf):
    s = (content or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    try:
        data = json.loads(s)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    out = {}
    for f in _ASSIST_REQUIRED[wf]:
        v = data.get(f)
        if not isinstance(v, str) or not v.strip():
            return None
        out[f] = v.strip()
    return out


def _assist_call_openai(wf, text, scope):
    base = os.environ.get("AI_STUDIO_LLM_BASE_URL", "").rstrip("/")
    key = os.environ.get("AI_STUDIO_LLM_API_KEY", "")
    model = os.environ.get("AI_STUDIO_LLM_MODEL", "")
    if not base or not model:
        return None
    user = text if not scope else f"{text}\nedit_scope={scope}"
    payload = {"model": model, "temperature": 0.4,
               "messages": [{"role": "system", "content": _assist_llm_system_prompt(wf)},
                            {"role": "user", "content": user}]}
    req = urllib.request.Request(
        base + "/chat/completions", data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 **({"Authorization": "Bearer " + key} if key else {})})
    with urllib.request.urlopen(req, timeout=ASSIST_HTTP_TIMEOUT) as r:
        data = json.loads(r.read())
    content = data["choices"][0]["message"]["content"]
    return _assist_parse_llm_json(content, wf)


def _assist_call_ollama(wf, text, scope):
    # CPU-only 硬闸门：只有运维显式确认（环境变量=1）才允许调用；否则一律不调用。
    if os.environ.get("AI_STUDIO_OLLAMA_CPU_ONLY", "") != "1":
        return None
    host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
    model = os.environ.get("AI_STUDIO_OLLAMA_MODEL", "")
    if not model:
        return None
    user = text if not scope else f"{text}\nedit_scope={scope}"
    payload = {"model": model, "stream": False,
               "options": {"num_gpu": 0, "temperature": 0.4},
               "messages": [{"role": "system", "content": _assist_llm_system_prompt(wf)},
                            {"role": "user", "content": user}]}
    req = urllib.request.Request(
        host + "/api/chat", data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=ASSIST_HTTP_TIMEOUT) as r:
        data = json.loads(r.read())
    content = (data.get("message") or {}).get("content")
    return _assist_parse_llm_json(content, wf)


class PromptAssistReq(BaseModel):
    workflow_type: str = ""
    user_input: str = ""
    ref_image: str | None = None
    edit_scope: str | None = None
    provider: str = "auto"


@app.post("/api/prompt/assist")
def prompt_assist(req: PromptAssistReq):
    """Skill 提示词助手：只生成结构化提示词文本。不入队、不触 GPU、不写任何文件。"""
    wf = (req.workflow_type or "").strip()
    if wf not in ASSIST_WORKFLOWS:
        raise HTTPException(400, {"reason": "assist_bad_workflow",
                                  "detail": "workflow_type 必须是 " + "/".join(ASSIST_WORKFLOWS)})
    text = (req.user_input or "").strip()
    if not text:
        raise HTTPException(400, {"reason": "assist_empty_input", "detail": "user_input 不能为空"})
    if len(text) > ASSIST_MAX_INPUT:
        raise HTTPException(400, {"reason": "assist_input_too_long",
                                  "detail": f"user_input 超长（上限 {ASSIST_MAX_INPUT} 字符）"})
    provider = (req.provider or "auto").strip()
    if provider not in ASSIST_PROVIDERS:
        raise HTTPException(400, {"reason": "assist_bad_provider",
                                  "detail": "provider 必须是 " + "/".join(ASSIST_PROVIDERS)})
    scope = None
    if req.edit_scope is not None:
        if wf != "sdxl_i2i":
            raise HTTPException(400, {"reason": "assist_bad_scope",
                                      "detail": "edit_scope 仅适用于 sdxl_i2i"})
        scope = req.edit_scope.strip()
        if scope not in ("local", "global"):
            raise HTTPException(400, {"reason": "assist_bad_scope",
                                      "detail": "edit_scope 必须是 local/global"})
    # 参考图：只做项目既有安全路径校验（与 Qwen 原图同一套边界），绝不上传外部
    ref_rel = None
    if req.ref_image is not None and str(req.ref_image).strip():
        ref_rel = str(req.ref_image).strip()
        if len(ref_rel) > ASSIST_MAX_REF:
            raise HTTPException(400, {"reason": "assist_ref_too_long", "detail": "ref_image 超长"})
        _qwen_input_image(ref_rel)      # 越界/不存在/类型不符 → 400/404，先于任何生成

    ctx = {"edit_scope": scope or "global", "ref_image": ref_rel}
    result = _assist_offline(wf, text, ctx)
    result["ref_image"] = ref_rel

    if provider != "offline":
        idle = _assist_b2_idle()
        tried = []
        order = ([provider] if provider in ("openai", "ollama")
                 else ["openai", "ollama"])
        for name in order:
            if not idle:
                result["notes"] += " B2 非空闲或状态不明，外部 LLM 未调用，离线模板接管。"
                break
            try:
                fn = _assist_call_openai if name == "openai" else _assist_call_ollama
                got = fn(wf, text, scope)   # 只传意图文本，不传图片/路径
                if got:
                    for f in _ASSIST_FIELDS:
                        result[f] = got.get(f)
                    result["provider"] = name
                    result["fallback"] = False
                    result["notes"] = f"外部文本 LLM（{name}）生成；B2 空闲前置已确认。"
                    break
                tried.append(name)
            except Exception:
                tried.append(name)
        else:
            if tried:
                result["notes"] += " 外部 LLM 未配置/失败，离线模板接管。"
    return result


class RevealReq(BaseModel):
    name: str

@app.post("/api/reveal")
def reveal(req: RevealReq):
    # allow_root: 支持"打开输出目录"（name 为空串）
    # allow_dir : 允许直接定位子目录
    p = safe_resolve(OUT_ROOT, req.name, allow_root=True, allow_dir=True)
    if p.is_dir():
        subprocess.Popen(["explorer", str(p)])
    else:
        subprocess.Popen(["explorer", "/select,", str(p)])
    return {"ok": True}


class DubReq(BaseModel):
    video: str
    prompt: str = ""
    steps: int = 25
    cfg: float = 4.5
    seed: int | None = None


@app.post("/api/dub")
def dub(req: DubReq):
    # 路径边界：只接受 OUT_ROOT 内的相对标识
    # 越界 / 绝对路径 / 含 .. 穿越 -> 400；不存在 -> 404
    src = safe_resolve(OUT_ROOT, req.video)
    dur = probe_duration(str(src))
    tmp = "_dub_" + src.name
    shutil.copy2(str(src), os.path.join(INPUT_ROOT, tmp))
    api = json.load(open(TPL_DUB, encoding="utf-8"))
    api["1"]["inputs"]["video"] = tmp
    api["1"]["inputs"]["force_rate"] = 25.0
    seed = req.seed if req.seed is not None else random.randint(1, 2**31 - 1)
    d = round(dur, 3)
    api["4"]["inputs"].update(duration=d, steps=req.steps, cfg=req.cfg,
                              seed=seed, prompt=req.prompt)
    api["5"]["inputs"]["filename_prefix"] = "mmaudio/" + src.stem
    return enqueue_task("dub", "dub", api, req.model_dump(),
                        workflow_id="mmaudio_v2a_api", seed=seed,
                        dub={"video": str(src), "duration": d})


_DRV = {"ts": 0.0, "items": []}


# ---- B3-3：成片画廊 60 秒循环合成（纯 CPU，独立于 B2 队列）----
LOOP60_TARGET = 60.0
LOOP60_MIN = 58.0
LOOP60_MAX = 62.0
_LOOP60_LOCK = threading.Lock()
_LOOP60_ACTIVE = {}          # 源文件名 -> 开始时间戳，防同一视频并发合成


class Loop60Req(BaseModel):
    filename: str


def probe_video_detail(path):
    """读取循环合成所需的全部参数。

    返回 dict：width/height/fps(Fraction)/frames(实际解码帧数)/duration/audio(None 或 dict)。
    帧数用 -count_frames 实测，不靠时长×帧率推算。
    """
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries",
         "stream=width,height,r_frame_rate,avg_frame_rate,nb_read_frames,duration",
         "-of", "json", path],
        capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "").strip().splitlines()[-1:] or "ffprobe 失败")
    try:
        st = json.loads(r.stdout)["streams"][0]
    except Exception:
        raise RuntimeError("ffprobe 输出无法解析")
    try:
        w = int(st["width"])
        h = int(st["height"])
        frames = int(st["nb_read_frames"])
    except Exception:
        raise RuntimeError("无法读取宽高或实际帧数")
    fps = None
    for key in ("avg_frame_rate", "r_frame_rate"):
        v = st.get(key) or ""
        try:
            f = Fraction(v)          # 正确处理 30000/1001 这类分数帧率
        except Exception:
            continue
        if f > 0:
            fps = f
            break
    if fps is None:
        raise RuntimeError("无法读取帧率")
    try:
        dur = float(st.get("duration") or 0)
    except Exception:
        dur = 0.0

    a = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=codec_name,sample_rate,channels,duration",
         "-of", "json", path],
        capture_output=True, text=True, timeout=120)
    audio = None
    if a.returncode == 0:
        try:
            ast = json.loads(a.stdout).get("streams") or []
        except Exception:
            ast = []
        if ast:
            s = ast[0]
            try:
                audio = {"codec": s.get("codec_name"),
                         "sample_rate": int(s.get("sample_rate") or 0),
                         "channels": int(s.get("channels") or 0),
                         "duration": float(s.get("duration") or 0)}
            except Exception:
                audio = {"codec": s.get("codec_name"), "sample_rate": 0,
                         "channels": 0, "duration": 0.0}
            if audio["sample_rate"] <= 0:
                audio = None
    return {"width": w, "height": h, "fps": fps, "frames": frames,
            "duration": dur, "audio": audio}


@app.post("/api/gallery/loop60")
def gallery_loop60(req: Loop60Req):
    """把画廊里的成片合成为 60 秒无缝循环片（CPU 编码，不进 B2 队列、不占 GPU）。

    循环语义：单次循环取源片前 N-1 帧（丢掉末帧冗余重叠），再整段重复 L 次；
    音频按同一有效循环时长切片后精确重复，避免逐轮累积漂移。
    """
    # 路径边界：只接受 OUT_ROOT 内的相对文件名；越界/绝对路径/.. -> 400，不存在 -> 404
    src = safe_resolve(OUT_ROOT, req.filename, exts=(".mp4",))
    dst = src.with_name(src.stem + "_60s_loop.mp4")
    if dst.exists():
        raise HTTPException(409, "目标文件已存在，不覆盖: " + dst.name)

    with _LOOP60_LOCK:
        if src.name in _LOOP60_ACTIVE:
            raise HTTPException(409, "该视频正在合成中: " + src.name)
        _LOOP60_ACTIVE[src.name] = time.time()

    tmp = str(dst) + ".part"
    try:
        try:
            info = probe_video_detail(str(src))
        except Exception as e:
            raise HTTPException(400, "无法读取视频参数: " + str(e))

        w, h = info["width"], info["height"]
        fps, n_frames, audio = info["fps"], info["frames"], info["audio"]
        if n_frames < 2:
            raise HTTPException(400, f"帧数不足（{n_frames}），无法循环")

        valid = n_frames - 1                     # 每轮有效帧数
        per_loop = valid / float(fps)            # 每轮有效时长
        loops = max(1, int(round(LOOP60_TARGET / per_loop)))
        total = loops * per_loop
        if total < LOOP60_MIN:
            loops += 1
            total = loops * per_loop
        elif total > LOOP60_MAX and loops > 1:
            loops -= 1
            total = loops * per_loop
        if not (LOOP60_MIN <= total <= LOOP60_MAX):
            raise HTTPException(400, f"单次循环 {per_loop:.3f}s 无法凑到 58–62 秒")

        fps_str = f"{fps.numerator}/{fps.denominator}"
        vf = (f"[0:v]select=not(eq(mod(n\\,{n_frames})\\,{valid})),"
              f"setpts=N/({fps.numerator}/{fps.denominator}*TB)[v]")
        af = ""
        if audio:
            sr = audio["sample_rate"]
            samples = int(round(per_loop * sr))
            af = (f"[1:a]atrim=0:{per_loop:.6f},apad=whole_dur={per_loop:.6f},"
                  f"asetpts=N/SR/TB,aloop=loop={loops - 1}:size={samples}[a]")

        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y",
               "-stream_loop", str(loops - 1), "-i", str(src)]
        if audio:
            cmd += ["-i", str(src)]
        cmd += ["-filter_complex", vf + (";" + af if audio else ""), "-map", "[v]"]
        if audio:
            cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
        cmd += ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
                "-r", fps_str, "-movflags", "+faststart", "-f", "mp4", tmp]

        t0 = time.time()
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        except subprocess.TimeoutExpired:
            raise HTTPException(504, "合成超时（>1800 秒）")
        if r.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) == 0:
            tail = (r.stderr or "").strip().splitlines()[-3:]
            raise HTTPException(500, "FFmpeg 合成失败: " + (" | ".join(tail) or "无输出"))
        elapsed = time.time() - t0

        # 落盘前复核：时长、分辨率、音轨，通过才原子替换为正式文件名
        try:
            out = probe_video_detail(tmp)
        except Exception as e:
            raise HTTPException(500, "输出校验失败: " + str(e))
        if not (LOOP60_MIN <= out["duration"] <= LOOP60_MAX):
            raise HTTPException(500, f"输出时长 {out['duration']:.3f}s 不在 58–62 秒")
        if (out["width"], out["height"]) != (w, h):
            raise HTTPException(500, "输出分辨率与源片不一致")
        if audio and not out["audio"]:
            raise HTTPException(500, "源片有音轨但输出没有音轨")

        os.replace(tmp, dst)
        return {"ok": True, "source": src.name, "output": dst.name, "path": str(dst),
                "width": out["width"], "height": out["height"], "fps": fps_str,
                "src_frames": n_frames, "loop_frames": valid, "loops": loops,
                "duration": round(out["duration"], 3),
                "has_audio": bool(out["audio"]),
                "audio_duration": round(out["audio"]["duration"], 3) if out["audio"] else None,
                "size": os.path.getsize(dst), "elapsed": round(elapsed, 2)}
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        with _LOOP60_LOCK:
            _LOOP60_ACTIVE.pop(src.name, None)


def probe_wh(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height", "-of", "csv=p=0", path],
                       capture_output=True, text=True, timeout=30)
    w, h = r.stdout.strip().split(",")[:2]
    return int(w), int(h)


def find_driver(name):
    # 与 /api/dub 同类边界：驱动名同样会触发 copy2 进 INPUT_ROOT
    # 非法名一律视为"不存在"，不泄露路径细节
    for d in DRIVER_DIRS:
        if not os.path.isdir(d):
            continue
        try:
            return str(safe_resolve(d, name, exts=VIDEO_EXTS))
        except HTTPException:
            continue
    return None


@app.get("/api/drivers")
def drivers():
    if _DRV["items"] and time.time() - _DRV["ts"] < 30:
        return _DRV["items"]
    items = []
    for d in DRIVER_DIRS:
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if not f.lower().endswith((".mp4", ".webm", ".mov")):
                continue
            p = os.path.join(d, f)
            try:
                w, h = probe_wh(p)
            except Exception:
                w = h = 0
            items.append({"name": f, "dir": d, "size": os.path.getsize(p), "w": w, "h": h,
                          "width": w, "height": h,
                          "default_crop_x": max(0, (w - CROP_W) // 2),
                          "crop_ok": bool(w >= CROP_W and h >= CROP_H),
                          "crop": [max(0, (w - CROP_W) // 2), max(0, (h - CROP_H) // 2)]})
    _DRV.update({"ts": time.time(), "items": items})
    return items


@app.get("/api/driver-preview")
def driver_preview(name: str, crop_x: int = 0):
    """Animate 驱动视频裁切预览：返回 512×896 的真实裁切 JPEG（不落盘、不走 GPU）。

    name 只允许命中驱动素材库中的文件（经 safe_resolve），不接受任意路径。
    """
    src = find_driver(name)
    if not src:
        raise HTTPException(404, "驱动素材不存在: " + name)
    try:
        w, h = probe_wh(src)
    except Exception:
        raise HTTPException(400, "无法读取驱动视频元数据")
    if w < CROP_W or h < CROP_H:
        raise HTTPException(400, f"视频尺寸 {w}×{h} 不足以裁切 {CROP_W}×{CROP_H}")
    cx = min(max(int(crop_x), 0), w - CROP_W)
    cy = (h - CROP_H) // 2
    t0 = time.perf_counter()
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", src,
         "-frames:v", "1", "-an", "-sn", "-dn",
         "-vf", f"crop={CROP_W}:{CROP_H}:{cx}:{cy}",
         "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "3", "-"],
        capture_output=True, timeout=20)
    if r.returncode != 0 or not r.stdout:
        msg = (r.stderr or b"").decode("utf-8", "ignore").strip().splitlines()
        raise HTTPException(500, "裁切预览失败: " + (msg[-1] if msg else "ffmpeg 无输出"))
    ms = int((time.perf_counter() - t0) * 1000)
    return Response(content=r.stdout, media_type="image/jpeg",
                    headers={"X-Crop-X": str(cx), "X-Crop-Y": str(cy),
                             "X-Crop-W": str(CROP_W), "X-Crop-H": str(CROP_H),
                             "X-Crop-Ms": str(ms)})


@app.get("/api/presets")
def presets():
    return [{
        "id": "velina",
        "label": "维琳娜（Illustrious）",
        "checkpoint": "aMixIllustrious_aMix.safetensors",
        "lora": "Velina_ZZZ_Illustrious_v09.safetensors",
        "strength": 0.9,
        "positive": ("masterpiece, best quality, absurdres, 2.5d style, semi-realistic anime, "
                     "1girl, solo, velina \\(creator:wiehhg\\), detailed eyes, soft lighting, "
                     "rim light, glossy skin, depth of field, clean background"),
        "negative": ("lowres, bad anatomy, bad hands, extra fingers, missing fingers, deformed, "
                     "child, loli, flat color, 3d render, text, watermark, jpeg artifacts"),
    }]


@app.websocket("/ws")
async def ws_status(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            with _lock:
                s = dict(STATE)
            if s.get("started") and s["status"] == "running":
                s["elapsed"] = round(time.time() - s["started"], 1)
            await ws.send_json(s)
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        return
    except Exception:
        return


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8090, log_level="warning")
