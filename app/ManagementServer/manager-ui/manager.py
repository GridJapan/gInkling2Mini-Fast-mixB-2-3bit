#!/usr/bin/env python3
"""Inkling 2 Mini Fast mixB 管理サーバー（Windows・NVIDIA）。

GridJapan の「ローカルLLM管理ウィンドウ for Windows」を元に、モデルを Inkling 2 Mini Fast mixB の 1 つにした版。
Python 標準ライブラリだけを使う。やること:
  - model-profiles/*.json に登録したモデルの一覧と、モデルごとの設定（model-settings/<id>.json）
  - モデルごとの API の口（監視プロキシ）。待機（チェック）中は口だけが立ち、依頼が来たら llama-server を起動して読み込む。
    使われない時間が続いたら llama-server を止めて VRAM・メモリを空ける（LLM_IDLE_STOP_SECONDS。既定 300 秒）
  - 置き去りを防ぐ: 画面（Electron・ブラウザ）の合図が無く、API の依頼も一定時間（既定 600 秒）無ければ、モデルを降ろして
    管理サーバー自身も終わる（LLM_MANAGER_IDLE_EXIT_SECONDS か _internal\\manager-settings.json の idleExitSeconds。0 で終わらない）。
    画面が開いている間は終わらない。AI や試験の道具は ManagementServer\\use-manager.py（start・stop・run）で、使う直前に起動し、使ったら止める
  - llama-server（CUDA 版）の起動・状態確認・停止。GPU の空きに合わせて、MoE の専門家の層を GPU と CPU に分ける
  - 管理ウィンドウ（Electron）への画面と API（127.0.0.1 だけ）
チャットのアプリ（OpenCode など）は開かない・その終了とも連動しない（結合ランチャーを作らない方針）。
場所は決め打ちしない。このファイルの場所（<作業場>\\_internal\\manager-ui）から作業場を求める。
"""
from __future__ import annotations

import atexit
import ctypes
import http.client
import json
import os
import re
import secrets
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
import traceback
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

UI_DIR = Path(__file__).resolve().parent            # <作業場>\_internal\manager-ui
INTERNAL = UI_DIR.parent                             # <作業場>\_internal
WORKSPACE = INTERNAL.parent                          # <作業場>
PROFILE_DIR = INTERNAL / "model-profiles"
MODEL_SETTINGS_DIR = INTERNAL / "model-settings"
ENGINES_DIR = WORKSPACE / "engines"
RUN_DIR = INTERNAL / "run"
LOG_DIR = INTERNAL / "logs"
PID_FILE = RUN_DIR / "manager.pid"
PORT_FILE = RUN_DIR / "manager-port"
ACTIVE_MODEL_FILE = RUN_DIR / "active-model.json"
LISTEN_PORTS_FILE = RUN_DIR / "listen-ports.json"
SHUTDOWN_MARKER = RUN_DIR / "manager-shutdown-requested"
API_TOKEN_FILE = RUN_DIR / "api-token"
MANAGER_TOKEN_FILE = RUN_DIR / "manager-ui-token"
LOG_FILE = LOG_DIR / "manager.log"

MANAGER_UI_PORT = 49294          # 既定。使えなければ空いている番号にして run\manager-port に書く
DISCOVERY_PORT = 58374
DISCOVERY_SERVICE = "qwen-local-llm-v1"
HEARTBEAT_TIMEOUT = 45.0         # 画面の合図がこれだけ途切れ、Electron も居なければ、全部止めて終わる
STATUS_CACHE_SECONDS = 0.15
SLOW_CACHE_SECONDS = 1.5         # nvidia-smi・netstat・LAN の確かめはこの間隔より頻繁に呼ばない
IDLE_STOP_SECONDS = max(0, int(os.environ.get("LLM_IDLE_STOP_SECONDS", "300") or 0))
MANAGER_SETTINGS_FILE = INTERNAL / "manager-settings.json"


def _manager_idle_exit_seconds() -> int:
    """画面も API の依頼も無いときに、管理サーバーが自分で終わるまでの秒（既定 600。0 なら終わらない）。
    環境変数 LLM_MANAGER_IDLE_EXIT_SECONDS が先、無ければ _internal\\manager-settings.json の idleExitSeconds。"""
    raw = os.environ.get("LLM_MANAGER_IDLE_EXIT_SECONDS")
    if raw is None:
        try:
            value = json.loads(MANAGER_SETTINGS_FILE.read_text(encoding="utf-8")).get("idleExitSeconds")
            raw = str(value) if isinstance(value, int) and not isinstance(value, bool) else None
        except (OSError, ValueError, AttributeError):
            raw = None
    try:
        return max(0, int(raw)) if raw is not None else 600
    except ValueError:
        return 600


MANAGER_IDLE_EXIT_SECONDS = _manager_idle_exit_seconds()
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,39}$")
AI_TARGET_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._()+-][A-Za-z0-9._ ()+-]{0,150}$")


# ---------------------------------------------------------------- 秘密・ログ

def _secret_file(path: Path) -> str:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    try:
        token = path.read_text(encoding="utf-8").strip()
        if len(token) >= 40:
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(48)
    path.write_text(token + "\n", encoding="utf-8")
    return token


MANAGER_TOKEN = _secret_file(MANAGER_TOKEN_FILE)
API_TOKEN = _secret_file(API_TOKEN_FILE)
_log_lock = threading.Lock()


def log(message: str) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    text = str(message).replace(API_TOKEN, "<api-token>").replace(MANAGER_TOKEN, "<manager-token>")
    with _log_lock, LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")


# ---------------------------------------------------------------- Windows のプロセス・メモリ（ctypes）

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
_k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
_k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
_k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
INVALID_HANDLE = ctypes.c_void_p(-1).value


class _MemEx(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


class _MemStatus(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class _ProcEntry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


_k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcEntry)]
_k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcEntry)]


def _ft(ft: wintypes.FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def process_image(pid: int) -> str:
    """PID の実行ファイルのパス（読めなければ・終わっていれば空）。"""
    if pid <= 0:
        return ""
    handle = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        code = wintypes.DWORD()
        if _k32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != STILL_ACTIVE:
            return ""
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        return buf.value if _k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else ""
    finally:
        _k32.CloseHandle(handle)


def processes_named(exe_name: str) -> list[int]:
    """実行ファイル名（llama-server.exe など）が一致するプロセスの PID。"""
    snap = _k32.CreateToolhelp32Snapshot(0x2, 0)
    if not snap or snap == INVALID_HANDLE:
        return []
    pids: list[int] = []
    try:
        entry = _ProcEntry()
        entry.dwSize = ctypes.sizeof(_ProcEntry)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() == exe_name.lower():
                pids.append(int(entry.th32ProcessID))
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return pids


def total_memory_gb() -> float:
    st = _MemStatus()
    st.dwLength = ctypes.sizeof(_MemStatus)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
    return st.ullTotalPhys / (1024 ** 3)


def run_hidden(args: list[str], timeout: float = 10.0, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=CREATE_NO_WINDOW, env=env)


def kill_tree(pid: int) -> None:
    try:
        run_hidden(["taskkill", "/PID", str(pid), "/T", "/F"], timeout=15)
    except (OSError, subprocess.SubprocessError) as error:
        log(f"taskkill 失敗 PID {pid}: {error}")


_cpu_prev: dict[int, tuple[float, float, float]] = {}
_NCPU = max(1, os.cpu_count() or 1)


def process_metrics(pid: int) -> dict[str, float]:
    """PID の CPU 使用率（PC 全体に対する %）と、ワーキングセット（GB。タスクマネージャーの「メモリ」に近い）。"""
    out = {"cpuPercent": 0.0, "memoryGB": 0.0}
    handle = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid) if pid > 0 else None
    if not handle:
        return out
    try:
        c, e, k, u = (wintypes.FILETIME() for _ in range(4))
        if _k32.GetProcessTimes(handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
            cpu_s, wall = (_ft(k) + _ft(u)) / 1e7, time.monotonic()
            prev = _cpu_prev.get(pid)   # （前に測った時刻, そのときの CPU 秒, そのときの %）
            if prev is None:
                _cpu_prev[pid] = (wall, cpu_s, 0.0)
            elif wall - prev[0] >= 0.1:   # 0.1 秒より短い間隔では測り直さない（前の値を返す）
                percent = max(0.0, min(100.0, (cpu_s - prev[1]) / (wall - prev[0]) / _NCPU * 100))
                _cpu_prev[pid] = (wall, cpu_s, percent)
                out["cpuPercent"] = percent
            else:
                out["cpuPercent"] = prev[2]
        mem = _MemEx()
        mem.cb = ctypes.sizeof(_MemEx)
        if _k32.K32GetProcessMemoryInfo(handle, ctypes.byref(mem), mem.cb):
            out["memoryGB"] = mem.WorkingSetSize / (1024 ** 3)
    finally:
        _k32.CloseHandle(handle)
    return out


# ---------------------------------------------------------------- 間をおいて測るもの（GPU・待ち受け・LAN のアドレス）

_slow_lock = threading.Lock()
_slow: dict[str, tuple[float, object]] = {}


def _cached(key: str, max_age: float, fn):
    now = time.monotonic()
    with _slow_lock:
        hit = _slow.get(key)
        if hit and now - hit[0] < max_age:
            return hit[1]
    value = fn()
    with _slow_lock:
        _slow[key] = (time.monotonic(), value)
    return value


def gpu_info(max_age: float = SLOW_CACHE_SECONDS) -> dict[str, object]:
    """GPU 全体の VRAM と使用率（nvidia-smi）。WDDM ではプロセスごとの VRAM は取れないので、GPU 全体の値を出す。"""
    def read() -> dict[str, object]:
        try:
            res = run_hidden(["nvidia-smi", "--query-gpu=name,memory.used,memory.free,memory.total,utilization.gpu",
                              "--format=csv,noheader,nounits"], timeout=5)
            name, used, free, total, util = [x.strip() for x in res.stdout.strip().splitlines()[0].split(",")]
            return {"name": name, "usedMiB": int(float(used)), "freeMiB": int(float(free)), "totalMiB": int(float(total)),
                    "utilPercent": float(util) if util.replace(".", "", 1).isdigit() else 0.0}
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return {}
    return _cached("gpu", max_age, read)


def listen_table(max_age: float = SLOW_CACHE_SECONDS) -> dict[int, list[tuple[int, str]]]:
    """待ち受け中の TCP ポート → [(PID, 待ち受けのアドレス:ポート)]（netstat -ano）。"""
    def read() -> dict[int, list[tuple[int, str]]]:
        table: dict[int, list[tuple[int, str]]] = {}
        try:
            out = run_hidden(["netstat", "-ano", "-p", "tcp"], timeout=8).stdout
        except (OSError, subprocess.SubprocessError):
            return table
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0] == "TCP" and parts[3] == "LISTENING":
                try:
                    port, pid = int(parts[1].rsplit(":", 1)[1]), int(parts[4])
                except (ValueError, IndexError):
                    continue
                table.setdefault(port, []).append((pid, parts[1]))
        return table
    return _cached("listen", max_age, read)


def listener_pid(port: int, max_age: float = SLOW_CACHE_SECONDS) -> int:
    entries = listen_table(max_age).get(port) or []
    return entries[0][0] if entries else 0


def lan_address(max_age: float = 10.0) -> str:
    def read() -> str:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1", 9))   # 何も送らない。経路から自分のアドレスを選ばせるだけ
                ip = s.getsockname()[0]
            if not ip.startswith(("127.", "169.254.")):
                return ip
        except OSError:
            pass
        return ""
    return _cached("lan", max_age, read)


def port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def http_ok(port: int, path: str = "/health", expected: tuple[str, ...] = ("ok",), host: str = "127.0.0.1", timeout: float = 0.8) -> bool:
    try:
        with urlopen(f"http://{host}:{port}{path}", timeout=timeout) as response:
            body = response.read(2048).decode("utf-8", "replace")
            return response.status == 200 and any(x in body for x in expected)
    except (OSError, URLError, TimeoutError, ValueError, http.client.HTTPException):
        return False


# ---------------------------------------------------------------- モデルの登録（プロファイル）

profile_errors: list[str] = []
_profiles_cache: dict[str, object] = {"at": 0.0, "value": []}


def _valid_port(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1024 <= value <= 65535


KV_CACHE_TYPES = {"f16", "q8_0", "q4_0"}


def context_tier(profile: dict[str, object], ctx: int) -> dict[str, object]:
    """文脈の長さに合う段（contextTiers のうち maxContext が ctx 以上の最初の段。無ければ最後の段）。"""
    tiers = profile.get("contextTiers") or []
    if not isinstance(tiers, list) or not tiers:
        return {}
    return next((t for t in tiers if ctx <= int(t["maxContext"])), tiers[-1])


def validate_profile(data: object, source: str) -> tuple[dict[str, object] | None, str]:
    """プロファイル 1 件を確かめる。正しければ（プロファイル, ""）、だめなら（None, 理由）。"""
    if not isinstance(data, dict):
        return None, f"{source}: JSON オブジェクトではありません"
    mid = data.get("id")
    if not isinstance(mid, str) or not ID_RE.fullmatch(mid):
        return None, f"{source}: id は英小文字・数字・_ で 40 文字まで"
    for key in ("name", "apiModel"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            return None, f"{source}: {key} がありません"
    if not _valid_port(data.get("proxyPort")) or not _valid_port(data.get("serverPort")) or data["proxyPort"] == data["serverPort"]:
        return None, f"{source}: proxyPort・serverPort は 1024〜65535 の異なる番号"
    engine = data.get("engine")
    if not isinstance(engine, dict) or engine.get("type") != "llama-server":
        return None, f"{source}: engine.type は llama-server だけに対応"
    if not isinstance(engine.get("dirName"), str) or not SAFE_NAME_RE.fullmatch(engine["dirName"]):
        return None, f"{source}: engine.dirName はフォルダ名 1 つ（区切りを含めない）"
    if not isinstance(engine.get("minBuild", 0), int):
        return None, f"{source}: engine.minBuild は数"
    if not isinstance(engine.get("pathPrepend", []), list) or not all(isinstance(x, str) for x in engine.get("pathPrepend", [])):
        return None, f"{source}: engine.pathPrepend はフォルダの文字列の並び"
    model = data.get("model")
    if not isinstance(model, dict) or not isinstance(model.get("dirName"), str) or not SAFE_NAME_RE.fullmatch(model["dirName"]):
        return None, f"{source}: model.dirName はフォルダ名 1 つ"
    files = model.get("files")
    if not isinstance(files, dict) or "model" not in files:
        return None, f"{source}: model.files.model がありません"
    for role, spec in files.items():
        if role not in ("model", "mmproj") or not isinstance(spec, dict):
            return None, f"{source}: model.files に使えるのは model と mmproj"
        if not isinstance(spec.get("name"), str) or not SAFE_NAME_RE.fullmatch(spec["name"]) or not spec["name"].lower().endswith(".gguf"):
            return None, f"{source}: model.files.{role}.name は .gguf のファイル名 1 つ"
        if "size" in spec and (not isinstance(spec["size"], int) or spec["size"] <= 0):
            return None, f"{source}: model.files.{role}.size はバイト数"
    args = data.get("args", [])
    if not isinstance(args, list) or not all(isinstance(x, str) for x in args):
        return None, f"{source}: args は文字列の並び"
    blocked = {"-m", "--model", "--mmproj", "--host", "--port", "--alias", "--api-key"}
    if any(x in blocked for x in args):
        return None, f"{source}: args に {sorted(blocked)} は書かない（管理サーバーが付ける）"
    network = data.get("network", {})
    if not isinstance(network, dict):
        return None, f"{source}: network はオブジェクト"
    if network.get("allowLanDefault") is True and network.get("authRequiredWhenLan") is not True:
        return None, f"{source}: LAN を既定で許可するなら authRequiredWhenLan を true に"
    vram = data.get("vram")
    if vram is not None:
        layers = vram.get("expertLayerMiB") if isinstance(vram, dict) else None
        order = vram.get("gpuLayerOrder", list(range(len(layers or []))) if isinstance(vram, dict) else None)
        if (not isinstance(layers, list) or not all(isinstance(x, (int, float)) and x > 0 for x in layers)
                or not isinstance(order, list) or sorted(order) != list(range(len(layers)))):
            return None, f"{source}: vram.expertLayerMiB（層ごとの MiB）と gpuLayerOrder（0〜層数-1 の並べ替え）を正しく"
    tiers = data.get("contextTiers", [])
    if (not isinstance(tiers, list) or not all(isinstance(t, dict) and isinstance(t.get("maxContext"), int) and t["maxContext"] > 0 for t in tiers)
            or [t["maxContext"] for t in tiers] != sorted({t["maxContext"] for t in tiers})):
        return None, f"{source}: contextTiers は maxContext（数）の小さい順の並び"
    for t in tiers:
        if "kvCacheType" in t and t["kvCacheType"] not in KV_CACHE_TYPES:
            return None, f"{source}: contextTiers の kvCacheType は {sorted(KV_CACHE_TYPES)} のどれか"
        if not isinstance(t.get("argsWhenOffloading", []), list) or not all(isinstance(x, str) for x in t.get("argsWhenOffloading", [])):
            return None, f"{source}: contextTiers の argsWhenOffloading は文字列の並び"
    return {**data, "_source": source}, ""


def model_profiles(max_age: float = 2.0) -> list[dict[str, object]]:
    """model-profiles\\*.json を読む（2 秒は読み直さない）。同じ id・同じポートのものは後のほうを外す。"""
    now = time.monotonic()
    if now - float(_profiles_cache["at"]) < max_age:
        return list(_profiles_cache["value"])  # type: ignore[arg-type]
    found: list[dict[str, object]] = []
    errors: list[str] = []
    used_ports: dict[int, str] = {}
    for path in sorted(PROFILE_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            errors.append(f"{path.name}: 読めません: {error}")
            continue
        profile, why = validate_profile(data, path.name)
        if profile is None:
            errors.append(why)
            continue
        if any(p["id"] == profile["id"] for p in found):
            errors.append(f"{path.name}: id {profile['id']} が重複しています")
            continue
        clash = [str(used_ports[x]) for x in (profile["proxyPort"], profile["serverPort"]) if x in used_ports]
        if clash:
            errors.append(f"{path.name}: ポートが {', '.join(clash)} と重なっています")
            continue
        used_ports[int(profile["proxyPort"])] = str(profile["id"])  # type: ignore[arg-type]
        used_ports[int(profile["serverPort"])] = str(profile["id"])  # type: ignore[arg-type]
        found.append(profile)
    found.sort(key=lambda x: (int(x.get("menuOrder", 1000)) if isinstance(x.get("menuOrder"), int) else 1000, str(x["name"])))
    if errors != profile_errors:
        for e in errors:
            log(f"モデル設定を読み込めません: {e}")
    profile_errors[:] = errors
    _profiles_cache.update({"at": now, "value": found})
    return list(found)


def profile_by_id(model_id: str) -> dict[str, object] | None:
    return next((p for p in model_profiles() if p["id"] == model_id), None)


def _model_settings_file(model_id: str) -> Path:
    return MODEL_SETTINGS_DIR / f"{model_id}.json"


def raw_model_settings(model_id: str) -> dict[str, object]:
    try:
        data = json.loads(_model_settings_file(model_id).read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_model_settings(model_id: str, data: dict[str, object]) -> None:
    MODEL_SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    path = _model_settings_file(model_id)
    temp = path.with_suffix(".json.new")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def settings(model_id: str | None = None) -> dict[str, object]:
    """表示中（または指定）のモデルの設定。プロファイルの値に、その PC の model-settings\\<id>.json を重ねる。"""
    profiles = model_profiles()
    if not profiles:
        return {"proxyPort": 8230, "serverPort": 8231, "allowLan": False, "supportsLan": False, "supportsApiToken": False,
                "modelName": "ローカルLLM", "modelId": "", "apiModel": "local-llm", "backend": "llama.cpp", "_profile": {}}
    wanted = model_id if model_id is not None else selected_model_id()
    profile = next((p for p in profiles if p["id"] == wanted), profiles[0])
    data = raw_model_settings(str(profile["id"]))
    defaults = profile.get("defaults", {}) if isinstance(profile.get("defaults"), dict) else {}
    proxy, server = data.get("proxyPort", profile["proxyPort"]), data.get("serverPort", profile["serverPort"])
    if not _valid_port(proxy) or not _valid_port(server) or proxy == server:
        proxy, server = profile["proxyPort"], profile["serverPort"]
    network = profile.get("network", {}) if isinstance(profile.get("network"), dict) else {}
    lan_supported = network.get("supportsLan") is True and network.get("supportsApiToken") is True and network.get("authRequiredWhenLan") is True
    allow_lan = data.get("allowLan", network.get("allowLanDefault", False))
    allow_lan = allow_lan is True and lan_supported

    def num(key: str, fallback: int, low: int, high: int) -> int:
        value = data.get(key, defaults.get(key, fallback))
        return value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else fallback

    gel = data.get("gpuExpertLayers", defaults.get("gpuExpertLayers", "auto"))
    if not (gel == "auto" or (isinstance(gel, int) and not isinstance(gel, bool) and gel >= 0)):
        gel = "auto"
    ctx = num("contextSize", 32768, 2048, 1048576)
    tier = context_tier(profile, ctx)
    # -ub・KV の型・mmproj を GPU に置くか: その PC の設定 → 文脈の段 → defaults の順
    ub = data.get("ubatch", tier.get("ubatch", defaults.get("ubatch", 512)))
    ub = ub if isinstance(ub, int) and not isinstance(ub, bool) and 1 <= ub <= 4096 else 512
    kv = data.get("kvCacheType", tier.get("kvCacheType", defaults.get("kvCacheType", "q8_0")))
    kv = kv if kv in KV_CACHE_TYPES else "q8_0"
    mm = data.get("mmprojOnGpu", tier.get("mmprojOnGpu", defaults.get("mmprojOnGpu", True)))
    mm = mm if isinstance(mm, bool) else True
    return {"proxyPort": proxy, "serverPort": server, "allowLan": allow_lan, "supportsLan": lan_supported,
            "supportsApiToken": network.get("supportsApiToken") is True,
            "contextSize": ctx, "ubatch": ub, "kvCacheType": kv, "mmprojOnGpu": mm,
            "argsWhenOffloading": [str(x) for x in tier.get("argsWhenOffloading", [])],
            "tierMarginMiB": tier.get("marginMiB") if isinstance(tier.get("marginMiB"), (int, float)) else None,
            "tierComputeMiB": tier.get("computeMiB") if isinstance(tier.get("computeMiB"), (int, float)) else None,
            "gpuExpertLayers": gel,
            "backend": str(profile.get("backend", "llama.cpp")),
            "proxyPortLabel": str(profile.get("proxyPortLabel", "OpenAI互換APIポート")),
            "serverPortLabel": str(profile.get("serverPortLabel", "llama-serverポート")),
            "features": {k: v for k, v in profile.get("features", {}).items() if v is True} if isinstance(profile.get("features"), dict) else {},
            "modelName": str(profile["name"]), "modelId": str(profile["id"]), "apiModel": str(profile["apiModel"]),
            "modelDir": data.get("modelDir") if isinstance(data.get("modelDir"), str) else "",
            "engineDir": data.get("engineDir") if isinstance(data.get("engineDir"), str) else "",
            "enginePathPrepend": _engine_path_prepend(profile, data),
            "_profile": profile}


def _engine_path_prepend(profile: dict[str, object], data: dict[str, object]) -> list[str]:
    """llama-server を起動するとき PATH の先頭に足すフォルダ（自分でビルドした llama.cpp が使う CUDA の DLL など）。
    その PC の model-settings の enginePathPrepend が先、無ければプロファイルの engine.pathPrepend。"""
    value = data.get("enginePathPrepend")
    if not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
        engine = profile.get("engine", {}) if isinstance(profile.get("engine"), dict) else {}
        value = engine.get("pathPrepend", [])  # type: ignore[union-attr]
    return [str(x) for x in value if str(x).strip()] if isinstance(value, list) else []


def _read_active() -> dict[str, object]:
    try:
        data = json.loads(ACTIVE_MODEL_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_active(data: dict[str, object]) -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    temp = ACTIVE_MODEL_FILE.with_suffix(".json.new")
    temp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(ACTIVE_MODEL_FILE)


def selected_model_id() -> str:
    return str(_read_active().get("activeModel", ""))


def select_model_id(model_id: str) -> None:
    _write_active({**_read_active(), "activeModel": model_id})


def saved_standby_ids() -> list[str]:
    """待機にするモデル（チェックを入れたもの）。覚えが無ければ、表示中のモデル 1 つ。"""
    known = [str(x["id"]) for x in model_profiles()]
    saved = _read_active().get("standbyModels")
    if isinstance(saved, list):
        return [x for x in known if x in saved]
    current = str(settings().get("modelId", ""))
    return [current] if current in known else []


def set_saved_standby(model_id: str, enabled: bool) -> None:
    ids = [x for x in saved_standby_ids() if x != model_id]
    if enabled:
        ids.append(model_id)
    _write_active({**_read_active(), "standbyModels": list(dict.fromkeys(ids))})


# ---------------------------------------------------------------- 場所を探す（モデル・llama.cpp）

def _uniq(paths: list[Path]) -> list[Path]:
    seen, out = set(), []
    for p in paths:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def model_dir_candidates(p: dict[str, object]) -> list[Path]:
    name = str(p["_profile"]["model"]["dirName"])  # type: ignore[index]
    cands: list[Path] = []
    if p.get("modelDir"):
        cands.append(Path(str(p["modelDir"])))
    if os.environ.get("LOCAL_LLM_MODELS_DIR"):
        cands.append(Path(os.environ["LOCAL_LLM_MODELS_DIR"]) / name)
    cands.append(WORKSPACE / "models" / name)
    return _uniq(cands)


def engine_dir_candidates(p: dict[str, object]) -> list[Path]:
    name = str(p["_profile"]["engine"]["dirName"])  # type: ignore[index]
    cands: list[Path] = []
    if p.get("engineDir"):
        cands.append(Path(str(p["engineDir"])))
    cands.append(ENGINES_DIR / name)
    return _uniq(cands)


def find_engine(p: dict[str, object]) -> Path | None:
    for d in engine_dir_candidates(p):
        if (d / "llama-server.exe").exists():
            return d / "llama-server.exe"
    return None


def engine_env(p: dict[str, object], exe: Path) -> dict[str, str]:
    """llama-server の環境変数。PATH の先頭に enginePathPrepend のフォルダと exe のフォルダを足す
    （自分でビルドした llama.cpp は、cublas などの DLL を CUDA Toolkit の bin から読むため）。"""
    env = dict(os.environ)
    extra = [str(x) for x in p.get("enginePathPrepend", []) or []] + [str(exe.parent)]  # type: ignore[union-attr]
    env["PATH"] = os.pathsep.join([*extra, env.get("PATH", "")])
    return env


_build_cache: dict[str, int] = {}


def engine_build(exe: Path, env: dict[str, str] | None = None) -> int:
    """llama-server --version の build 番号（読めなければ 0）。"""
    key = f"{exe}|{exe.stat().st_mtime_ns}|{(env or {}).get('PATH', '')[:400]}"
    if key not in _build_cache:
        try:
            res = run_hidden([str(exe), "--version"], timeout=30, env=env)
            text = (res.stdout or "") + (res.stderr or "")
            m = re.search(r"build\s+(\d+)", text) or re.search(r"version:\s*(\d+)\s*\(", text)
            _build_cache[key] = int(m.group(1)) if m else 0
        except (OSError, subprocess.SubprocessError, ValueError):
            _build_cache[key] = 0
    return _build_cache[key]


# ---------------------------------------------------------------- VRAM の見積もりと、専門家（MoE）の置き場所

def runtime_mib(vram: dict[str, object], ctx: int, ub: int, kv_type: str, compute_mib: float | None = None) -> float:
    """実行時の分（KV＋計算用の領域）の見積もり MiB。
    kvMiBPer1kContext があれば: KV（全文脈の層。文脈に比例）＋ kvFixedMiB（SWA など。文脈によらない）＋
    計算用の領域（文脈 × -ub に比例する分と -ub に比例する分。computeMinMiB より小さくはならない）。
    無ければ古い式（runtimeMiBAt32k を文脈と -ub に比例させる）。
    compute_mib（文脈の段の computeMiB。実測の値）があれば、計算用の領域は式でなくその値を使う
    （inkling-fast は計算用の領域が文脈 × -ub に比例しないため。2026-11-28）。"""
    per1k = vram.get("kvMiBPer1kContext")
    if isinstance(per1k, dict):
        kv = float(per1k.get(kv_type, per1k.get("q8_0", 0))) * ctx / 1024
        kv_fixed = vram.get("kvFixedMiB", {})
        kv += float(kv_fixed.get(kv_type, 0)) if isinstance(kv_fixed, dict) else 0.0
        if compute_mib is not None:
            return kv + float(compute_mib)
        compute = (float(vram.get("computeMiBPerUbatchPer1kContext", 0)) * ub * ctx / 1024
                   + float(vram.get("computeMiBPerUbatch", 0)) * ub)
        return kv + max(float(vram.get("computeMinMiB", 0)), compute)
    rt32 = float(vram.get("runtimeMiBAt32k", 1200))
    rt_base = float(vram.get("runtimeBaseMiB", 400))
    return rt_base + max(0.0, rt32 - rt_base) * (ctx / 32768) * (ub / float(vram.get("runtimeUbatch", 256)))


def plan_gpu_layers(p: dict[str, object], free_mib: int) -> tuple[int, list[int], int] | str:
    """（GPU に置く専門家の層の数, CPU に置く層の番号, 見積もり MiB）か、足りないときの説明。
    vram が無いプロファイルは、見積もりをせずに全部 GPU に置く。"""
    vram = p["_profile"].get("vram")  # type: ignore[union-attr]
    if not isinstance(vram, dict):
        return 0, [], 0
    layers = [float(x) for x in vram["expertLayerMiB"]]
    order = [int(x) for x in vram.get("gpuLayerOrder", list(range(len(layers))))]
    ctx, ub = int(p["contextSize"]), int(p["ubatch"])
    fixed = float(vram.get("fixedMiB", 0))
    if p.get("mmprojOnGpu", True) and p["_profile"]["model"]["files"].get("mmproj"):  # type: ignore[index]
        fixed += float(vram.get("mmprojMiB", 0))
    runtime = runtime_mib(vram, ctx, ub, str(p.get("kvCacheType", "q8_0")),
                          float(p["tierComputeMiB"]) if p.get("tierComputeMiB") is not None else None)
    margin = float(p["tierMarginMiB"] if p.get("tierMarginMiB") is not None else vram.get("marginMiB", 300))
    base = fixed + runtime + margin
    if free_mib < base:
        return (f"GPU の空きメモリが {free_mib / 1024:.1f}GB しかありません（文脈 {ctx:,}・-ub {ub} では、専門家を全部 CPU に置いても "
                f"{base / 1024:.1f}GB 以上が要ります）。GPU を使うアプリを閉じるか、_internal\\model-settings\\{p['modelId']}.json の "
                "contextSize・ubatch を下げてください。")
    fixed_n = p.get("gpuExpertLayers")
    if isinstance(fixed_n, int):
        n = max(0, min(len(layers), fixed_n))
    else:
        n, used = 0, base
        for idx in order:
            if used + layers[idx] > free_mib:
                break
            used += layers[idx]
            n += 1
    on_gpu = set(order[:n])
    need = base + sum(layers[i] for i in on_gpu)
    return n, sorted(i for i in range(len(layers)) if i not in on_gpu), int(need)


def server_command(p: dict[str, object], exe: Path, model: Path, mmproj: Path | None, cpu_layers: list[int]) -> list[str]:
    prof = p["_profile"]
    args = [str(a).replace("{contextSize}", str(p["contextSize"])).replace("{ubatch}", str(p["ubatch"]))
            .replace("{kvCacheType}", str(p.get("kvCacheType", "q8_0")))
            for a in prof.get("args", [])]  # type: ignore[union-attr]
    cmd = [str(exe), "-m", str(model)]
    if mmproj is not None:
        cmd += ["--mmproj", str(mmproj)]
        if not p.get("mmprojOnGpu", True):
            cmd.append("--no-mmproj-offload")
    cmd += ["--alias", str(p["apiModel"]), *args, "--host", "127.0.0.1", "--port", str(p["serverPort"])]
    vram = prof.get("vram") if isinstance(prof.get("vram"), dict) else {}  # type: ignore[union-attr]
    if cpu_layers:
        pattern = str(vram.get("expertTensorPattern", r"ffn_.*_exps\.weight"))
        cmd += ["-ot", r"blk\.(" + "|".join(str(i) for i in cpu_layers) + r")\." + pattern + "=CPU"]
        cmd += [str(x) for x in vram.get("argsWhenOffloading", [])]
        cmd += [str(x) for x in p.get("argsWhenOffloading", [])]  # type: ignore[union-attr]
    return cmd


def preflight(p: dict[str, object]) -> tuple[Path, Path, Path | None, list[int]] | str:
    """起動前の確かめ。だめなら、何が足りないかの文を返す。"""
    prof = p["_profile"]
    files = prof["model"]["files"]  # type: ignore[index]
    found_dir = None
    cands = model_dir_candidates(p)
    for d in cands:
        if (d / files["model"]["name"]).exists():
            found_dir = d
            break
    if found_dir is None:
        names = "\n".join(spec["name"] for spec in files.values())
        return ("モデルが見つかりません。次のどれかのフォルダに置いてください（別の場所なら _internal\\model-settings\\"
                f"{p['modelId']}.json の modelDir にフォルダを書く）:\n" + "\n".join(str(c) for c in cands) + "\n" + names)
    paths: dict[str, Path] = {}
    for role, spec in files.items():
        path = found_dir / spec["name"]
        if not path.exists():
            return f"見つかりません: {path}"
        size = spec.get("size")
        if isinstance(size, int) and path.stat().st_size != size:
            return (f"ファイルの大きさが違います（途中で止まったダウンロードの可能性）: {path} "
                    f"今 {path.stat().st_size:,} バイト／正しくは {size:,} バイト")
        paths[role] = path
    exe = find_engine(p)
    engine = prof["engine"]  # type: ignore[index]
    if exe is None:
        return (f"llama-server が見つかりません。llama.cpp（{engine.get('release', '')} の Windows CUDA 版）を次のどれかに展開してください:\n"
                + "\n".join(str(c) for c in engine_dir_candidates(p)))
    min_build = int(engine.get("minBuild", 0))
    build = engine_build(exe, engine_env(p, exe))
    if min_build and build < min_build:
        return f"llama.cpp が古いか、版を読めません（build {build or '不明'}）。このモデルは build {min_build} 以上が要ります: {exe}"
    gpu = gpu_info(max_age=0)
    if not gpu:
        return "NVIDIA の GPU（nvidia-smi）が見つかりません。この管理ウィンドウは NVIDIA の GPU が前提です。"
    plan = plan_gpu_layers(p, int(gpu["freeMiB"]))
    if isinstance(plan, str):
        return plan
    n, cpu_layers, need = plan
    if need:
        log(f"起動の見積もり: {p['modelId']} GPU の空き {gpu['freeMiB']}MiB・文脈 {p['contextSize']}・-ub {p['ubatch']}・"
            f"KV {p.get('kvCacheType')}・mmproj {'GPU' if p.get('mmprojOnGpu', True) else 'CPU'} → "
            f"専門家を GPU に {n} 層・CPU に {len(cpu_layers)} 層（見積もり {need}MiB）")
    return paths["model"], exe, paths.get("mmproj"), cpu_layers


# ---------------------------------------------------------------- モデルごとの状態（llama-server・監視プロキシ）

state_lock = threading.RLock()
state: dict[str, object] = {
    "last_heartbeat": None, "electron_heartbeat": None, "last_client": "unknown", "started_at": time.monotonic(),
    "starting": False, "starting_id": "", "error": "", "closing": False, "shut_down": False, "shutdown_failed": False,
    "server": None, "ui_port": 0, "standby": set(), "operation_id": "", "operation": "", "shutdown_thread": None,
    "last_activity": time.monotonic(),   # API の依頼（モデルの口・管理の操作）が最後に来た時刻。置き去りの判定に使う
}
operation_lock = threading.Lock()
models_lock = threading.Lock()
models: dict[str, dict[str, object]] = {}   # id → {proc, pid, lastUsed, inflight, loadLock, proxy, proxyPort, proxyLan, rx, tx}
clients_lock = threading.Lock()
clients: dict[str, dict[str, object]] = {}
ai_action_lock = threading.Lock()
ai_action: dict[str, object] = {"current": None, "results": {}}


def model_state(model_id: str) -> dict[str, object]:
    with models_lock:
        return models.setdefault(model_id, {"proc": None, "pid": 0, "lastUsed": 0.0, "inflight": 0, "loadLock": threading.Lock(),
                                            "proxy": None, "proxyPort": 0, "proxyLan": None, "rx": 0, "tx": 0, "exe": ""})


def server_pid(p: dict[str, object]) -> int:
    """このモデルの llama-server の PID。管理サーバーが起動したもの、または前の管理サーバーが残したもの（同じ llama.cpp で、同じポート）。"""
    ms = model_state(str(p["modelId"]))
    pid = int(ms["pid"] or 0)
    if pid and process_image(pid):
        return pid
    port_pid = listener_pid(int(p["serverPort"]))
    exe = find_engine(p)
    if port_pid and exe and process_image(port_pid).lower() == str(exe).lower():
        ms["pid"] = port_pid
        return port_pid
    return 0


def server_ready(p: dict[str, object]) -> bool:
    prof = p["_profile"]
    health = prof.get("health", {}) if isinstance(prof.get("health"), dict) else {}  # type: ignore[union-attr]
    spec = health.get("server", {}) if isinstance(health.get("server"), dict) else {}
    return http_ok(int(p["serverPort"]), str(spec.get("path", "/health")), tuple(spec.get("expected", ["ok"])))


def ensure_loaded(model_id: str) -> tuple[bool, str]:
    """モデルを読み込む（llama-server を起動して応答を待つ）。すでに応答していれば何もしない。"""
    p = settings(model_id)
    if p.get("modelId") != model_id:
        return False, "このモデルは登録されていません"
    ms = model_state(model_id)
    with ms["loadLock"]:  # type: ignore[union-attr]
        if server_ready(p):
            if not ms["lastUsed"]:
                ms["lastUsed"] = time.monotonic()
            return True, "モデルは読み込み済みです"
        with state_lock:
            state["starting_id"] = model_id
            state["starting"] = True
            state["error"] = ""
        try:
            with gpu_switch_lock:   # GPU は 1 枚。読み込みは 1 つずつ行い、ほかのモデルを先に降ろす
                unload_other_models(model_id)
                return _start_server(p, ms)
        finally:
            with state_lock:
                state["starting"] = False
                state["starting_id"] = ""
            invalidate_status_cache()


gpu_switch_lock = threading.Lock()
SWITCH_WAIT_SECONDS = 600


def unload_other_models(model_id: str, wait_seconds: float | None = None) -> list[str]:
    """model_id を読み込む前に、読み込まれているほかのモデル（llama-server）を降ろす（API の口は残す）。
    12GB の GPU に 2 つは入らないため。ほかのモデルが依頼の途中なら、終わるまで待つ（wait_seconds まで。過ぎたら止める）。"""
    stopped: list[str] = []
    limit = SWITCH_WAIT_SECONDS if wait_seconds is None else wait_seconds
    for other in [str(x["id"]) for x in model_profiles() if x["id"] != model_id]:
        po, mo = settings(other), model_state(other)
        if not (int(mo["pid"] or 0) or server_pid(po)):
            continue
        deadline = time.monotonic() + limit
        while int(mo["inflight"]) > 0 and time.monotonic() < deadline:
            time.sleep(0.5)
        log(f"{other}: {model_id} を読み込むため、メモリから降ろします（API の口は残します）"
            + ("。依頼の途中でしたが待ちきれませんでした" if int(mo["inflight"]) > 0 else ""))
        stop_server(other)
        stopped.append(other)
    return stopped


def _start_server(p: dict[str, object], ms: dict[str, object]) -> tuple[bool, str]:
    model_id, port = str(p["modelId"]), int(p["serverPort"])
    exe = find_engine(p)
    # 前の管理サーバーが残した、このモデルの llama-server（読み込み途中で応答しないもの）は止める
    old = server_pid(p)
    if old:
        log(f"{model_id}: 応答しない llama-server を止めます: PID {old}")
        kill_tree(old)
        time.sleep(1.0)
    if port_busy(port):
        msg = f"ポート {port} を別のアプリが使っています。そのアプリを終了するか、⚙ でモデルサーバーのポートを変えてください。"
        _set_error(msg)
        return False, msg
    checked = preflight(p)
    if isinstance(checked, str):
        _set_error(checked)
        log(f"{model_id}: 起動前の確かめで停止: {checked}")
        return False, checked
    model, exe, mmproj, cpu_layers = checked
    cmd = server_command(p, exe, model, mmproj, cpu_layers)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    server_log = LOG_DIR / f"{model_id}.server.log"
    try:
        if server_log.exists():
            server_log.replace(server_log.with_suffix(".log.1"))
    except OSError:
        pass
    log(f"{model_id}: llama-server を起動します: " + " ".join(cmd))
    with open(server_log, "ab") as out:
        proc = subprocess.Popen(cmd, cwd=str(exe.parent), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP, env=engine_env(p, exe))
    ms.update({"proc": proc, "pid": proc.pid, "exe": str(exe)})
    write_listen_ports()
    timeout = p["_profile"].get("startupTimeoutSeconds", 300)  # type: ignore[union-attr]
    deadline = time.monotonic() + (min(1800, max(10, timeout)) if isinstance(timeout, int) else 300)
    started = time.monotonic()
    while time.monotonic() < deadline:
        if server_ready(p):
            ms["lastUsed"] = time.monotonic()
            log(f"{model_id}: llama-server が応答しました（PID {proc.pid}・{time.monotonic() - started:.1f} 秒）")
            return True, "モデルを読み込みました"
        if proc.poll() is not None:
            tail = ""
            try:
                tail = server_log.read_text(encoding="utf-8", errors="replace")[-900:]
            except OSError:
                pass
            ms.update({"proc": None, "pid": 0})
            msg = f"llama-server が終了しました（終了コード {proc.returncode}）。logs\\{server_log.name} を確認してください。{tail[-400:]}"
            _set_error(msg)
            log(f"{model_id}: {msg}")
            return False, "モデルの起動に失敗しました。ログを確認してください。"
        time.sleep(0.5)
    kill_tree(proc.pid)
    ms.update({"proc": None, "pid": 0})
    msg = f"{int(deadline - started)} 秒待ってもモデルが応答しません。logs\\{server_log.name} を確認してください。"
    _set_error(msg)
    return False, msg


def _set_error(message: str) -> None:
    with state_lock:
        state["error"] = message


def stop_server(model_id: str) -> bool:
    """llama-server だけを止める（監視プロキシは残す）。止まったら True。"""
    p = settings(model_id)
    ms = model_state(model_id)
    pids = {x for x in (int(ms["pid"] or 0), server_pid(p)) if x}
    exe = find_engine(p)
    if exe:   # 管理サーバーが落ちて残った、同じ llama.cpp・同じポートの llama-server も
        for pid in processes_named("llama-server.exe"):
            if process_image(pid).lower() == str(exe).lower() and listener_pid(int(p["serverPort"]), max_age=0) == pid:
                pids.add(pid)
    for pid in pids:
        if process_image(pid).lower().endswith("llama-server.exe"):
            kill_tree(pid)
    port = int(p["serverPort"])
    for _ in range(60):
        if not port_busy(port) and not any(process_image(x) for x in pids):
            break
        time.sleep(0.2)
    ok = not port_busy(port)
    if pids:
        log(f"{model_id}: llama-server を止めました（PID {sorted(pids)}）" if ok else f"{model_id}: llama-server が止まりません（PID {sorted(pids)}）")
    ms.update({"proc": None, "pid": 0, "lastUsed": 0.0})
    write_listen_ports()
    invalidate_status_cache()
    return ok


def write_listen_ports() -> None:
    """Electron が終了のときに待つポート（待機中のモデルの API の口と llama-server）。"""
    ports = []
    with state_lock:
        ids = list(state["standby"])  # type: ignore[arg-type]
    for mid in ids:
        p = settings(mid)
        ports += [int(p["proxyPort"]), int(p["serverPort"])]
    try:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        LISTEN_PORTS_FILE.write_text(json.dumps({"ports": sorted(set(ports))}) + "\n", encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------- API の口（監視プロキシ）

class ProxyServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    model_id = ""


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"   # 本文は接続を閉じて終わりを示す（ストリームをそのまま流せる）

    def log_message(self, *_args) -> None:
        pass

    def _json(self, status: int, value: dict) -> None:
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        model_state(self.server.model_id)["tx"] = int(model_state(self.server.model_id)["tx"]) + len(data)  # type: ignore[attr-defined]

    def _handle(self) -> None:
        model_id = self.server.model_id  # type: ignore[attr-defined]
        ms = model_state(model_id)
        path = urlsplit(self.path).path
        if path == "/health":
            self._json(200, {"status": "ok"})
            return
        address = self.client_address[0]
        if address not in ("127.0.0.1", "::1"):
            if not secrets.compare_digest(self.headers.get("Authorization", ""), f"Bearer {API_TOKEN}"):
                self._json(401, {"error": {"message": "APIキーが必要です（Authorization: Bearer …）", "type": "invalid_api_key"}})
                return
        with clients_lock:
            c = clients.setdefault(address, {"address": address, "requests": 0, "lastSeen": 0.0})
            c["requests"] = int(c["requests"]) + 1
            c["lastSeen"] = time.time()
        try:
            size = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            size = 0
        body = self.rfile.read(size) if 0 < size <= 512 * 1024 * 1024 else None
        ms["rx"] = int(ms["rx"]) + (len(body) if body else 0)
        p = settings(model_id)
        if path in ("/v1/models", "/models") and self.command == "GET" and not server_ready(p):
            # 一覧だけならモデルを読み込まない（接続の確かめで VRAM を使わせない）
            self._json(200, {"object": "list", "data": [{"id": p["apiModel"], "object": "model", "owned_by": "local"}]})
            return
        with models_lock:
            ms["inflight"] = int(ms["inflight"]) + 1
        state["last_activity"] = time.monotonic()
        try:
            ok, message = ensure_loaded(model_id)
            if not ok:
                self._json(503, {"error": {"message": f"モデルを読み込めません: {message}", "type": "model_unavailable"}})
                return
            self._forward(p, body)
        finally:
            with models_lock:
                ms["inflight"] = max(0, int(ms["inflight"]) - 1)
            ms["lastUsed"] = time.monotonic()
            state["last_activity"] = time.monotonic()

    def _forward(self, p: dict[str, object], body: bytes | None) -> None:
        ms = model_state(str(p["modelId"]))
        headers = {k: v for k, v in self.headers.items() if k.lower() in ("content-type", "accept")}
        headers["Accept-Encoding"] = "identity"
        conn = http.client.HTTPConnection("127.0.0.1", int(p["serverPort"]), timeout=3600)
        try:
            try:
                conn.request(self.command, self.path, body=body, headers=headers)
                resp = conn.getresponse()
            except OSError:
                self._json(502, {"error": {"message": "モデルが応答しません。管理ウィンドウで状態を確認してください。", "type": "model_unavailable"}})
                return
            self.send_response(resp.status)
            for key, value in resp.getheaders():
                if key.lower() in ("content-type", "cache-control"):
                    self.send_header(key, value)
            self.end_headers()
            while True:
                chunk = resp.read1(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
                ms["tx"] = int(ms["tx"]) + len(chunk)
                ms["lastUsed"] = time.monotonic()
        except (BrokenPipeError, ConnectionError, OSError):
            pass   # 利用側が切った。切れば llama-server も生成をやめる
        finally:
            conn.close()

    do_GET = do_POST = do_PUT = do_DELETE = do_OPTIONS = _handle  # noqa: N815


def start_proxy(p: dict[str, object]) -> None:
    ms = model_state(str(p["modelId"]))
    lan, port = bool(p["allowLan"]), int(p["proxyPort"])
    if ms["proxy"] is not None and ms["proxyPort"] == port and ms["proxyLan"] == lan:
        return
    stop_proxy(str(p["modelId"]))
    server = ProxyServer(("0.0.0.0" if lan else "127.0.0.1", port), ProxyHandler)
    server.model_id = str(p["modelId"])
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25}, name=f"api-proxy-{p['modelId']}", daemon=True).start()
    ms.update({"proxy": server, "proxyPort": port, "proxyLan": lan})
    log(f"{p['modelId']}: API の口を待ち受け: {'0.0.0.0' if lan else '127.0.0.1'}:{port}")


def stop_proxy(model_id: str) -> None:
    ms = model_state(model_id)
    server = ms["proxy"]
    ms.update({"proxy": None, "proxyPort": 0, "proxyLan": None})
    if server is not None:
        try:
            server.shutdown()  # type: ignore[union-attr]
            server.server_close()  # type: ignore[union-attr]
        except OSError as error:
            log(f"{model_id}: API の口の停止で例外: {error}")


def idle_stopper() -> None:
    """使われない時間が IDLE_STOP_SECONDS 続いたモデルを、メモリから降ろす（API の口は残す）。"""
    while not state["shut_down"]:
        time.sleep(5)
        if IDLE_STOP_SECONDS <= 0 or state["closing"]:
            continue
        with state_lock:
            ids = list(state["standby"])  # type: ignore[arg-type]
        for mid in ids:
            ms = model_state(mid)
            last = float(ms["lastUsed"] or 0)
            if not last or int(ms["inflight"]) > 0 or time.monotonic() - last < IDLE_STOP_SECONDS:
                continue
            if not ms["loadLock"].acquire(blocking=False):  # type: ignore[union-attr]
                continue
            try:
                if server_ready(settings(mid)) or server_pid(settings(mid)):
                    log(f"{mid}: {IDLE_STOP_SECONDS} 秒使われなかったので、モデルをメモリから降ろします（API の口は残します）")
                    stop_server(mid)
                ms["lastUsed"] = 0.0
            finally:
                ms["loadLock"].release()  # type: ignore[union-attr]


# ---------------------------------------------------------------- 待機・停止（画面の操作）

def start_model(p: dict[str, object], load: bool = True) -> dict[str, object]:
    """モデルを待機に入れる（API の口を立てる）。load=True ならモデルも読み込んで応答を確かめる。"""
    model_id = str(p.get("modelId", ""))
    if not model_id:
        return {"ok": False, "message": "モデルが登録されていません（model-profiles）"}
    invalidate_status_cache()
    try:
        start_proxy(p)
    except OSError as error:
        msg = f"API の口のポート {p['proxyPort']} を使えません（別のアプリが使用中）: {error}"
        _set_error(msg)
        return {"ok": False, "message": msg}
    with state_lock:
        state["standby"].add(model_id)  # type: ignore[union-attr]
        state["error"] = ""
    write_listen_ports()
    if not load:
        return {"ok": True, "message": "待機に入れました。APIに依頼が来るとモデルを読み込みます"}
    ok, message = ensure_loaded(model_id)
    return {"ok": ok, "message": "モデルとAPIが応答しています" if ok else message}


def release_model(model_id: str) -> dict[str, object]:
    """モデル（llama-server）と API の口を止める。"""
    stop_proxy(model_id)
    ok = stop_server(model_id)
    with state_lock:
        state["standby"].discard(model_id)  # type: ignore[union-attr]
    write_listen_ports()
    invalidate_status_cache()
    if not ok:
        msg = "llama-server を停止できませんでした。別のプロセスは安全のため停止していません。ログを確認してください。"
        _set_error(msg)
        return {"ok": False, "message": msg}
    return {"ok": True, "message": "モデルとプロキシを停止し、メモリとVRAMを解放しました"}


def release_all() -> dict[str, object]:
    with state_lock:
        ids = list(state["standby"])  # type: ignore[arg-type]
    with models_lock:
        ids += [mid for mid, ms in models.items() if ms["proxy"] is not None or ms["pid"]]
    for mid in dict.fromkeys(ids):
        result = release_model(mid)
        if not result["ok"]:
            return result
    return {"ok": True, "message": "待機中のモデルとプロキシをすべて停止し、メモリを解放しました"}


def start_saved_standby() -> None:
    """管理ウィンドウの起動時: チェックのあるモデルを待機に入れる（モデルは読み込まない）。"""
    for mid in saved_standby_ids():
        result = start_model(settings(mid), load=False)
        log(f"{mid}: 起動時の待機: {result['message']}")


# ---------------------------------------------------------------- 状態（画面の 0.2〜0.8 秒ごとの問い合わせ）

status_cache_lock = threading.Lock()
status_cache: dict[str, object] = {"at": 0.0, "value": None}
_net_prev: dict[str, tuple[float, int, int, float, float]] = {}


def invalidate_status_cache() -> None:
    with status_cache_lock:
        status_cache["at"] = 0.0
        status_cache["value"] = None


def network_rates(model_id: str) -> dict[str, float]:
    ms = model_state(model_id)
    now, rx, tx = time.monotonic(), int(ms["rx"]), int(ms["tx"])
    prev = _net_prev.get(model_id)
    if prev is None or now - prev[0] >= 0.5:
        rate_rx = (rx - prev[1]) / (now - prev[0]) / 1e6 if prev else 0.0
        rate_tx = (tx - prev[2]) / (now - prev[0]) / 1e6 if prev else 0.0
        _net_prev[model_id] = (now, rx, tx, max(0.0, rate_rx), max(0.0, rate_tx))
        prev = _net_prev[model_id]
    return {"netRxMBps": prev[3], "netTxMBps": prev[4]}


def verify_api_auth(host: str, port: int) -> str:
    """LAN のアドレスから、キー無しで 401・キー付きで 401 以外が返るか。"""
    def call(token: str | None) -> int:
        conn = http.client.HTTPConnection(host, port, timeout=2)
        try:
            conn.request("GET", "/v1/models", headers={"Authorization": f"Bearer {token}"} if token else {})
            return conn.getresponse().status
        finally:
            conn.close()
    try:
        if call(None) != 401:
            return "unauthenticated_access"
        return "ok" if call(API_TOKEN) != 401 else "token_rejected"
    except OSError:
        return "unreachable"


def effective_network(p: dict[str, object]) -> dict[str, object]:
    model_id = str(p["modelId"])
    ms = model_state(model_id)
    table = listen_table()
    proxy_l = [addr for _, addr in table.get(int(p["proxyPort"]), [])]
    server_l = [addr for _, addr in table.get(int(p["serverPort"]), [])]
    lan_listen = any(a.startswith("0.0.0.0:") or (not a.startswith("127.") and not a.startswith("[::1]")) for a in proxy_l)
    host = lan_address()
    if not p["allowLan"]:
        st, auth = ("unexpected_lan" if lan_listen else "off"), "not_required"
    elif ms["proxy"] is None or not lan_listen:
        st, auth = "not_listening", "unknown"
    else:
        auth = _cached(f"auth-{model_id}", 10.0, lambda: verify_api_auth(host, int(p["proxyPort"]))) if host else "no_lan_address"
        st = "active" if auth == "ok" else "auth_failed"
    return {"effectiveNetworkState": st, "effectiveAllowLan": st == "active", "authCheck": auth,
            "proxyListeners": proxy_l, "serverListeners": server_l,
            "serverLoopbackOnly": all(a.startswith("127.0.0.1:") for a in server_l)}


def recent_clients() -> list[dict[str, object]]:
    cutoff = time.time() - 600
    with clients_lock:
        items = [dict(c) for c in clients.values() if float(c["lastSeen"]) >= cutoff]
    return sorted(items, key=lambda c: float(c["lastSeen"]), reverse=True)[:20]


def standby_rows() -> list[dict[str, object]]:
    saved = set(saved_standby_ids())
    rows = []
    for profile in model_profiles():
        mid = str(profile["id"])
        p = settings(mid)
        ms = model_state(mid)
        loaded = server_ready(p)
        pid = server_pid(p) if loaded else 0
        m = process_metrics(pid) if pid else {"cpuPercent": 0.0, "memoryGB": None}
        rows.append({"id": mid, "name": str(profile["name"]), "enabled": mid in saved, "proxy": ms["proxy"] is not None,
                     "loaded": loaded, "memoryGB": m["memoryGB"], "cpuPercent": m["cpuPercent"],
                     "proxyPort": int(p["proxyPort"]), "serverPort": int(p["serverPort"]), "apiModel": str(p["apiModel"]),
                     "description": [str(x) for x in profile.get("description", []) if isinstance(x, str)] if isinstance(profile.get("description"), list) else [],
                     "features": p["features"]})
    return rows


def status_snapshot() -> dict[str, object]:
    now = time.monotonic()
    with status_cache_lock:
        if status_cache["value"] is not None and now - float(status_cache["at"]) < STATUS_CACHE_SECONDS:
            return dict(status_cache["value"])  # type: ignore[arg-type]
    p = settings()
    selected_id = str(p.get("modelId", ""))
    rows = standby_rows()
    with state_lock:
        standby = set(state["standby"])  # type: ignore[arg-type]
        starting_id, error = str(state["starting_id"]), str(state["error"])
        operation_id, operation = str(state["operation_id"]), str(state["operation"])
    total_cpu = total_mem = total_rx = total_tx = 0.0
    for row in rows:
        if row["proxy"]:
            rates = network_rates(str(row["id"]))
            total_rx += rates["netRxMBps"]
            total_tx += rates["netTxMBps"]
        if row["loaded"]:
            total_cpu += float(row["cpuPercent"] or 0)
            total_mem += float(row["memoryGB"] or 0)
    sel = next((r for r in rows if r["id"] == selected_id), {})
    gpu = gpu_info()
    public = {k: v for k, v in p.items() if not k.startswith("_")}
    value = {
        **public,
        "runningModelId": selected_id if selected_id in standby else "",
        "runningModelName": str(p.get("modelName", "")),
        "runningProxyPort": p["proxyPort"], "runningServerPort": p["serverPort"],
        "lanHost": lan_address(), "clients": recent_clients(),
        "proxy": bool(sel.get("proxy")), "model": bool(sel.get("loaded")),
        "models": [{"id": r["id"], "name": r["name"], "esp": False} for r in rows],
        "standbyModels": rows, "idleStopSeconds": IDLE_STOP_SECONDS, "managerIdleExitSeconds": MANAGER_IDLE_EXIT_SECONDS,
        "yarnState": "unknown", "dflash2State": "unknown", "espState": "unknown",
        "profileErrors": list(profile_errors),
        **(effective_network(p) if selected_id else {"effectiveNetworkState": "off", "effectiveAllowLan": False}),
        "memoryScope": "model_processes", "memoryGB": sel.get("memoryGB"), "cpuPercent": sel.get("cpuPercent", 0.0),
        "allCpuPercent": total_cpu, "allMemoryGB": total_mem, "allNetRxMBps": total_rx, "allNetTxMBps": total_tx,
        **(network_rates(selected_id) if selected_id else {"netRxMBps": 0.0, "netTxMBps": 0.0}),
        "totalMemoryGB": total_memory_gb(),
        # Windows には FLUX.2 連携が無い。その欄には GPU（VRAM と使用率）を出す
        "flux2Supported": False,
        "gpu": {"name": gpu.get("name", ""), "usedGB": gpu.get("usedMiB", 0) / 1024, "totalGB": gpu.get("totalMiB", 0) / 1024,
                "utilPercent": gpu.get("utilPercent", 0.0)} if gpu else None,
        "starting": bool(starting_id) and starting_id == selected_id, "startingModelId": starting_id, "error": error,
        "operationId": operation_id, "operation": operation, "platform": "windows",
    }
    with status_cache_lock:
        status_cache["at"] = time.monotonic()
        status_cache["value"] = value
    return dict(value)


# ---------------------------------------------------------------- LAN 上で見つけてもらう（UDP）

class DiscoveryHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        raw, sock = self.request
        try:
            query = json.loads(raw.decode("utf-8"))
            if query.get("service") != DISCOVERY_SERVICE:
                return
            with state_lock:
                ids = list(state["standby"])  # type: ignore[arg-type]
            host = lan_address()
            for mid in ids:
                p = settings(mid)
                if not p["allowLan"] or model_state(mid)["proxy"] is None:
                    continue
                reply = {"service": DISCOVERY_SERVICE, "name": "Inkling 2 Mini Fast mixB 管理ウィンドウ", "host": host,
                         "port": p["proxyPort"], "model": p["apiModel"], "apiBaseUrl": f"http://{host}:{p['proxyPort']}/v1"}
                sock.sendto(json.dumps(reply, ensure_ascii=False).encode("utf-8"), self.client_address)
        except (OSError, ValueError, TypeError):
            return


def serve_discovery() -> None:
    try:
        server = socketserver.ThreadingUDPServer(("0.0.0.0", DISCOVERY_PORT), DiscoveryHandler)
        server.daemon_threads = True
        log(f"LLM 検出用 UDP :{DISCOVERY_PORT} を待受")
        server.serve_forever(poll_interval=1.0)
    except OSError as error:
        log(f"LLM 検出用 UDP を待ち受けられません（ほかの管理ウィンドウが使用中）: {error}")


# ---------------------------------------------------------------- 終了・見張り

def electron_pid() -> int:
    try:
        return int((RUN_DIR / "electron.pid").read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 0


def electron_process_alive() -> bool:
    pid = electron_pid()
    image = process_image(pid).lower() if pid > 4 else ""
    return image.startswith(str(UI_DIR).lower()) and image.endswith("electron.exe")


def stop_electron(pid: int) -> None:
    """この作業場の Electron を止める（子を巻き込まない）。少し待って、この作業場の electron.exe が残っていれば 1 つずつ止める。"""
    try:
        run_hidden(["taskkill", "/PID", str(pid), "/F"], timeout=15)
    except (OSError, subprocess.SubprocessError) as error:
        log(f"Electron の停止に失敗 PID {pid}: {error}")
    prefix = str(UI_DIR).lower()
    for _ in range(20):
        left = [x for x in processes_named("electron.exe") if process_image(x).lower().startswith(prefix)]
        if not left:
            return
        time.sleep(0.2)
    for x in left:
        try:
            run_hidden(["taskkill", "/PID", str(x), "/F"], timeout=15)
        except (OSError, subprocess.SubprocessError):
            pass
    log(f"残った Electron の子プロセスを止めました: {left}")


def begin_shutdown(reason: str) -> None:
    with state_lock:
        if state["closing"]:
            return
        state["closing"] = True
    log(f"管理ウィンドウを終了します: {reason}")

    def worker() -> None:
        if not operation_lock.acquire(timeout=1300):
            log("管理操作が終わらないため、終了を取りやめました")
            with state_lock:
                state["closing"] = False
                state["shutdown_failed"] = True
            return
        try:
            result = release_all()
        finally:
            operation_lock.release()
        if not result["ok"]:
            log(f"停止に失敗したため管理サーバーは残します: {result['message']}")
            with state_lock:
                state["closing"] = False
                state["shutdown_failed"] = True
                state["error"] = str(result["message"])
            return
        try:
            RUN_DIR.mkdir(parents=True, exist_ok=True)
            SHUTDOWN_MARKER.write_text("closed\n", encoding="ascii")
        except OSError as error:
            log(f"終了済みマーカーを書き込めません: {error}")
        PID_FILE.unlink(missing_ok=True)
        PORT_FILE.unlink(missing_ok=True)
        # 画面（Electron）が残っていれば、記録された PID を、この作業場の electron.exe と確かめてから終わらせる
        # /T（子ごと）は使わない。「アプリ再起動」では Electron が起動した再起動スクリプト（PowerShell）が子として居て、
        # それまで止めると開き直せない。Electron の描画などの子は、本体が終わると一緒に終わる。残れば下で止める
        pid = electron_pid()
        if pid > 4 and pid != os.getpid():
            if electron_process_alive():
                stop_electron(pid)
                log(f"管理サーバー終了に伴い Electron を終了しました: PID {pid}")
            elif process_image(pid):
                log(f"electron.pid の PID がこの管理ウィンドウと一致しないため終了しません: PID {pid}")
        with state_lock:
            state["shut_down"] = True
        # 最後に管理サーバーを止める（先に止めると、メインが終わって、この後始末が途中で消える。Windows で確かめた）
        server = state.get("server")
        if server:
            server.shutdown()  # type: ignore[union-attr]

    thread = threading.Thread(target=worker, name="manager-shutdown", daemon=True)
    state["shutdown_thread"] = thread
    thread.start()


def idle_exit_due() -> float | None:
    """置き去りの自動終了の時刻を過ぎていれば、使われていない秒を返す（まだなら None）。依頼の途中・Electron が居るときは None。"""
    if MANAGER_IDLE_EXIT_SECONDS <= 0:
        return None
    with models_lock:
        busy = any(int(ms.get("inflight", 0)) > 0 for ms in models.values())
    if busy or any(state.get(k) for k in ("starting",)) or operation_lock.locked():
        state["last_activity"] = time.monotonic()
        return None
    idle = time.monotonic() - max(float(state["started_at"]), float(state["last_activity"]))  # type: ignore[arg-type]
    if idle < MANAGER_IDLE_EXIT_SECONDS:
        return None
    if electron_process_alive():
        return None
    return idle


def watchdog() -> None:
    stalled_logged = False
    kept_at = 0.0
    while not state["shut_down"]:
        time.sleep(1)
        if state["closing"]:
            continue
        with state_lock:
            last = state["last_heartbeat"]
            client = str(state["last_client"])
        if last is None:
            # 画面が一度も開いていない（AI・道具が画面なしで起動した）。API の依頼が無いまま MANAGER_IDLE_EXIT_SECONDS 過ぎたら終わる
            idle = idle_exit_due()
            if idle is not None and not state["shutdown_failed"]:
                begin_shutdown(f"no manager page and no API request for {idle:.0f}s")
            continue
        age = time.monotonic() - float(last)  # type: ignore[arg-type]
        if age <= 10:
            if stalled_logged:
                log(f"管理ウィンドウの合図が戻りました（{client}）")
            stalled_logged = False
            continue
        if age <= HEARTBEAT_TIMEOUT:
            if not stalled_logged:
                log(f"管理ウィンドウの合図が {age:.0f} 秒途切れています（{HEARTBEAT_TIMEOUT:.0f} 秒で判定）")
                stalled_logged = True
            continue
        if electron_process_alive():
            # 画面が開いている間は終わらない
            if time.monotonic() - kept_at > 300:
                log(f"合図が {age:.0f} 秒途切れていますが、Electron が動いているので止めません")
                kept_at = time.monotonic()
            continue
        begin_shutdown(f"{client} heartbeat timed out after {age:.1f}s and Electron is gone")


# ---------------------------------------------------------------- 管理画面の HTTP（127.0.0.1 だけ）

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args) -> None:
        pass

    def send_json(self, value: dict[str, object], status: int = 200) -> None:
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def is_local_request(self, check_origin: bool = False) -> bool:
        try:
            host = urlsplit(f"//{self.headers.get('Host', '')}")
            if host.hostname not in ("127.0.0.1", "localhost") or host.port != int(state["ui_port"]):  # type: ignore[arg-type]
                return False
            origin = self.headers.get("Origin")
            if check_origin and origin:
                parsed = urlsplit(origin)
                if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost") or parsed.port != int(state["ui_port"]):  # type: ignore[arg-type]
                    return False
            fetch_site = self.headers.get("Sec-Fetch-Site", "")
            return not (check_origin and fetch_site and fetch_site not in ("same-origin", "none"))
        except (TypeError, ValueError):
            return False

    def do_GET(self) -> None:  # noqa: N802
        if not self.is_local_request():
            self.send_error(403)
            return
        request_path = urlsplit(self.path).path
        if request_path in ("/", "/index.html"):
            self.serve_file("index.html", "text/html; charset=utf-8")
        elif request_path == "/renderer.js":
            self.serve_file("renderer.js", "text/javascript; charset=utf-8")
        elif request_path == "/style.css":
            self.serve_file("style.css", "text/css; charset=utf-8")
        elif request_path == "/api/health":
            with state_lock:
                hb, ehb = state["last_heartbeat"], state["electron_heartbeat"]
            self.send_json({"ok": True, "uiPort": state["ui_port"], "platform": "windows",
                            "pageActive": hb is not None and time.monotonic() - float(hb) < 3,  # type: ignore[arg-type]
                            "electronPageActive": ehb is not None and time.monotonic() - float(ehb) < 4})  # type: ignore[arg-type]
        elif request_path == "/api/settings":
            p = settings()
            public = {k: v for k, v in p.items() if not k.startswith("_")}
            public["models"] = [{"id": x["id"], "name": x["name"]} for x in model_profiles()]
            public["lanHost"] = lan_address()
            self.send_json(public)
        elif request_path == "/api/status":
            self.send_json(status_snapshot())
        elif request_path == "/api/ai-action":
            with ai_action_lock:
                self.send_json({"action": ai_action["current"]})
        elif request_path == "/api/ai-action/result":
            action_id = parse_qs(urlsplit(self.path).query).get("id", [""])[0]
            with ai_action_lock:
                result = ai_action["results"].get(action_id)  # type: ignore[union-attr]
                current = ai_action["current"]
                pending = bool(current and current.get("id") == action_id)  # type: ignore[union-attr]
            self.send_json({"id": action_id, "done": result is not None, "pending": pending, **(result or {})})
        else:
            self.send_error(404)

    def serve_file(self, name: str, content_type: str) -> None:
        data = (UI_DIR / name).read_bytes()
        if name == "index.html":
            data = data.replace(b"</head>", f'<meta name="manager-token" content="{MANAGER_TOKEN}"></head>'.encode("ascii"))
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:  # noqa: N802
        if self.client_address[0] not in ("127.0.0.1", "::1") or not self.is_local_request(check_origin=True):
            self.send_error(403)
            return
        if not secrets.compare_digest(self.headers.get("X-Manager-Token", ""), MANAGER_TOKEN):
            self.send_error(403)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size < 0 or size > 4096:
                self.send_json({"ok": False, "message": "リクエスト本文が大きすぎます"}, 413)
                return
            body = json.loads(self.rfile.read(size) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self.send_json({"ok": False, "message": "JSONの入力を読めません"}, 400)
            return
        if not isinstance(body, dict):
            self.send_json({"ok": False, "message": "JSONオブジェクトを指定してください"}, 400)
            return
        if self.path == "/api/credentials":
            current = settings()
            if not current.get("supportsApiToken") or not current.get("allowLan"):
                self.send_json({"ok": False, "message": "選択中のモデルではAPIキーを利用できません"}, 400)
                return
            self.send_json({"apiToken": API_TOKEN})
            return
        if self.path in {"/api/select-model", "/api/standby", "/api/start", "/api/restart", "/api/release", "/api/apply", "/api/esp-scale", "/api/close"}:
            if not operation_lock.acquire(blocking=False):
                self.send_json({"ok": False, "busy": True, "message": "別の管理操作を処理中です。完了後にもう一度お試しください。"}, 409)
                return
            with state_lock:
                state["operation_id"] = secrets.token_urlsafe(9)
                state["operation"] = self.path
                state["last_activity"] = time.monotonic()
            try:
                self.handle_control(body)
            finally:
                with state_lock:
                    state["operation_id"] = ""
                    state["operation"] = ""
                operation_lock.release()
            return
        if self.path == "/api/ai-action":
            target, action, value, label = body.get("target"), body.get("action"), body.get("value"), body.get("label", "")
            if (not isinstance(target, str) or not AI_TARGET_RE.fullmatch(target) or action not in ("click", "select", "check", "read")
                    or (action in ("select", "check") and not isinstance(value, (str, bool))) or not isinstance(label, str)):
                self.send_json({"ok": False, "message": "target（要素ID）・action（click / select / check / read）・value を正しく指定してください"}, 400)
                return
            with ai_action_lock:
                if ai_action["current"] is not None:
                    self.send_json({"ok": False, "busy": True, "message": "前のAI操作がまだ終わっていません"}, 409)
                    return
                action_id = secrets.token_urlsafe(9)
                ai_action["current"] = {"id": action_id, "target": target, "action": action, "value": value, "label": label[:80], "at": time.time()}
            log(f"AI操作を受け付けました: {action} #{target} {value if value is not None else ''} {label[:80]}")
            self.send_json({"ok": True, "id": action_id})
            return
        if self.path == "/api/ai-action/done":
            action_id = body.get("id")
            with ai_action_lock:
                current = ai_action["current"]
                if not current or current.get("id") != action_id:  # type: ignore[union-attr]
                    self.send_json({"ok": False, "message": "該当するAI操作がありません"}, 404)
                    return
                ai_action["current"] = None
                results = ai_action["results"]
                results[str(action_id)] = {"ok": body.get("ok") is True, "message": str(body.get("message", ""))[:500]}  # type: ignore[index]
                while len(results) > 50:  # type: ignore[arg-type]
                    results.pop(next(iter(results)))  # type: ignore[union-attr]
            log(f"AI操作が終わりました: {current.get('action')} #{current.get('target')} → {str(body.get('message', ''))[:200]}")  # type: ignore[union-attr]
            self.send_json({"ok": True})
            return
        if self.path == "/api/heartbeat":
            with state_lock:
                state["last_heartbeat"] = time.monotonic()
                state["last_client"] = "electron" if body.get("client") == "electron" else "browser"
                if state["last_client"] == "electron":
                    state["electron_heartbeat"] = state["last_heartbeat"]
                state["shutdown_failed"] = False
            stalled = body.get("stalledSeconds")
            if isinstance(stalled, (int, float)) and not isinstance(stalled, bool) and 5 <= stalled < 86400:
                who = {"electron": "管理ウィンドウの画面（renderer）", "electron-main": "管理ウィンドウの本体（main）"}.get(str(body.get("source") or body.get("client")), "ブラウザの画面")
                log(f"{who}が約 {stalled:.0f} 秒止まっていました（タイマーの遅れで検出）")
            self.send_json({"ok": True})
            return
        self.send_error(404)

    def handle_control(self, body: dict[str, object]) -> None:
        if self.path == "/api/close":
            self.send_json({"ok": True, "message": "停止しています。モデルとAPIを終了しています。"})
            begin_shutdown("close button confirmed")
            return
        if state.get("closing"):
            self.send_json({"ok": False, "busy": True, "message": "管理サーバーを停止中です"}, 409)
            return
        profiles = {str(x["id"]): x for x in model_profiles()}
        if self.path == "/api/select-model":
            model_id = body.get("modelId")
            if not isinstance(model_id, str) or model_id not in profiles:
                self.send_json({"ok": False, "message": "選択したモデルは登録されていません"}, 400)
                return
            select_model_id(model_id)
            invalidate_status_cache()
            self.send_json({"ok": True, "message": f"{profiles[model_id]['name']} を表示しています"})
            return
        if self.path == "/api/standby":
            model_id, enabled = body.get("modelId"), body.get("enabled")
            if not isinstance(model_id, str) or model_id not in profiles or not isinstance(enabled, bool):
                self.send_json({"ok": False, "message": "モデルと、待機にするか（true / false）を指定してください"}, 400)
                return
            name = str(profiles[model_id]["name"])
            if enabled:
                set_saved_standby(model_id, True)
                result = start_model(settings(model_id), load=False)
                if result["ok"]:
                    minutes = f"{IDLE_STOP_SECONDS // 60}分使われなければメモリから降ろします" if IDLE_STOP_SECONDS else "読み込んだあとはメモリに置いたままにします"
                    result["message"] = f"{name} を待機に入れました。APIに依頼が来るとモデルを読み込み、{minutes}"
                else:
                    release_model(model_id)
                    set_saved_standby(model_id, False)
            else:
                result = release_model(model_id)
                if result["ok"]:
                    set_saved_standby(model_id, False)
                    result["message"] = f"{name} の待機をやめ、モデルとプロキシを停止しました"
            self.send_json(result, 200 if result["ok"] else 500)
            return
        target = settings()
        model_id = str(target.get("modelId", ""))
        if not model_id:
            self.send_json({"ok": False, "message": "モデルが登録されていません（model-profiles）"}, 400)
            return
        if self.path == "/api/start":
            result = start_model(target)
            if result["ok"]:
                set_saved_standby(model_id, True)
            self.send_json(result, 200 if result["ok"] else 500)
            return
        if self.path == "/api/restart":
            stop_server(model_id)
            result = start_model(settings(model_id))
            if result["ok"]:
                set_saved_standby(model_id, True)
                result["message"] = "モデルとAPIを再起動し、応答を確認しました"
            self.send_json(result, 200 if result["ok"] else 500)
            return
        if self.path == "/api/release":
            result = release_model(model_id)
            if result["ok"]:
                set_saved_standby(model_id, False)
            self.send_json(result, 200 if result["ok"] else 500)
            return
        if self.path == "/api/esp-scale":
            self.send_json({"ok": False, "message": "Windows 版には ESP がありません"}, 400)
            return
        if self.path == "/api/apply":
            try:
                p, s = int(body["proxyPort"]), int(body["serverPort"])  # type: ignore[arg-type]
                allow_lan = body["allowLan"]
                if not isinstance(allow_lan, bool) or not (1024 <= p <= 65535 and 1024 <= s <= 65535 and p != s):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                self.send_json({"ok": False, "message": "異なるポート番号（1024〜65535）と接続範囲を指定してください"}, 400)
                return
            if allow_lan and not target.get("supportsLan"):
                self.send_json({"ok": False, "message": "このモデルはLAN待受とAPIキー認証に未対応です"}, 400)
                return
            others = [x for x in model_profiles() if x["id"] != model_id]
            if any(int(settings(str(x["id"]))[k]) in (p, s) for x in others for k in ("proxyPort", "serverPort")):
                self.send_json({"ok": False, "message": "ほかのモデルと同じポートは使えません"}, 400)
                return
            previous = raw_model_settings(model_id)
            was_loaded = server_ready(target)
            stopped = release_model(model_id)
            if not stopped["ok"]:
                self.send_json(stopped, 500)
                return
            write_model_settings(model_id, {**previous, "proxyPort": p, "serverPort": s, "allowLan": allow_lan})
            invalidate_status_cache()
            result = start_model(settings(model_id), load=was_loaded)
            if not result["ok"]:
                release_model(model_id)
                write_model_settings(model_id, previous)
                rollback = start_model(settings(model_id), load=was_loaded)
                result["message"] = f"{result['message']}。旧設定に戻しました" + ("" if rollback["ok"] else "が、起動し直せませんでした")
            else:
                set_saved_standby(model_id, True)
                result["message"] = "設定を適用しました。APIクライアントは新しい接続先を使ってください。"
            self.send_json(result, 200 if result["ok"] else 500)
            return
        self.send_error(404)


class ManagerServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False   # Windows では True だと、使用中のポートにも重ねて bind できてしまう


def main() -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if SHUTDOWN_MARKER.exists():
        log("終了済みマーカーを検出。モデルを起動せずに終わります")
        PID_FILE.unlink(missing_ok=True)
        PORT_FILE.unlink(missing_ok=True)
        return
    try:
        server = ManagerServer(("127.0.0.1", MANAGER_UI_PORT), Handler)
    except OSError as error:
        log(f"管理画面のポート {MANAGER_UI_PORT} を使えないので、空いている番号にします: {error}")
        server = ManagerServer(("127.0.0.1", 0), Handler)
    state["server"] = server
    state["ui_port"] = server.server_address[1]
    PID_FILE.write_text(str(os.getpid()), encoding="ascii")
    PORT_FILE.write_text(str(server.server_address[1]), encoding="ascii")
    model_profiles(max_age=0)
    threading.Thread(target=watchdog, name="manager-watchdog", daemon=True).start()
    threading.Thread(target=idle_stopper, name="idle-stopper", daemon=True).start()
    threading.Thread(target=serve_discovery, name="llm-discovery", daemon=True).start()
    log(f"Inkling 2 Mini Fast mixB 管理サーバー: http://127.0.0.1:{server.server_address[1]}/ ・Python {sys.version.split()[0]}・"
        f"登録 {len(model_profiles())} 件・使わなければ {IDLE_STOP_SECONDS} 秒でメモリから降ろす・"
        f"画面も API の依頼も無ければ {MANAGER_IDLE_EXIT_SECONDS} 秒で管理サーバーごと終わる（0 は終わらない）")
    atexit.register(lambda: log("管理サーバープロセスが終了しました"))

    def on_signal(signum, _frame) -> None:
        log(f"管理サーバーがシグナル {signum} を受信しました")
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    threading.Thread(target=start_saved_standby, name="model-start", daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
        PID_FILE.unlink(missing_ok=True)
        PORT_FILE.unlink(missing_ok=True)
        worker = state.get("shutdown_thread")
        if isinstance(worker, threading.Thread) and worker is not threading.current_thread():
            worker.join(timeout=20)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        log("管理サーバーの予期しない終了:\n" + traceback.format_exc())
        raise
