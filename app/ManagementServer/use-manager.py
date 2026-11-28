#!/usr/bin/env python3
"""Inkling 2 Mini Fast mixB の管理サーバーを、AI や試験の道具が「使う直前に起動し、使ったら必ず止める」ための道具。

AI（Claude Code など）は、管理ウィンドウや管理サーバーをバックグラウンドで起動しっぱなしにしない。
管理サーバーを使うときは、この道具の run（起動 → コマンド → 止める）か、start と stop を組にして使う。

使い方（Python 3.8 以降・標準ライブラリだけ）:
  python use-manager.py start            管理サーバーだけを画面なしで起動し、/api/health が返るまで待つ。既に動いていれば何もしない
  python use-manager.py stop             /api/close でモデル（llama-server）ごと止め、管理サーバー・llama-server・Electron が 0 になるまで確かめる
  python use-manager.py run -- <コマンド>  start → コマンド → 成否にかかわらず stop。コマンドの終了コードを返す
                                          （管理ウィンドウ（Electron）が開いていたときは利用者の画面なので止めない。そのことを出す）
  python use-manager.py status           動いているか・ポート・プロセスの数
  オプション: --workspace <作業場>（既定: このリポジトリの workspace）
             --idle-exit <秒>（start・run で、管理サーバーの置き去りの自動終了までの秒。既定は管理サーバーの既定 600）
             --load（start・run で、モデルを待機に入れて読み込みまで済ませる。無ければ API の口に依頼が来たときに読み込む）
             --model <id>（start・run で、先にそのモデル（model-profiles の id。例 inkling2_mixb）を選ぶ。--load と LLM_API_BASE はそのモデルになる。
                           ほかのモデルが読み込まれていれば、管理サーバーがそれを降ろしてから読み込む）
run のコマンドには、環境変数 LLM_MANAGER_URL（管理画面）と LLM_API_BASE（選択中のモデルの API の口 http://127.0.0.1:<port>/v1）を渡す。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent                      # <リポジトリ>\app\ManagementServer
DEFAULT_WS = HERE.parent.parent / "workspace"
CREATE_NO_WINDOW = 0x08000000
DETACHED = 0x00000008 | 0x00000200                           # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def say(msg: str) -> None:
    print(f"[use-manager] {msg}", flush=True)


class Ws:
    def __init__(self, path: Path) -> None:
        self.root = path
        self.internal = path / "_internal"
        self.run = self.internal / "run"
        self.manager_py = self.internal / "manager-ui" / "manager.py"

    def read(self, name: str) -> str:
        try:
            return (self.run / name).read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def port(self) -> int:
        v = self.read("manager-port")
        return int(v) if v.isdigit() else 0

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port()}" if self.port() else ""


def http(ws: Ws, method: str, path: str, body: dict | None = None, timeout: float = 10) -> dict | None:
    if not ws.port():
        return None
    headers = {"Content-Type": "application/json"}
    token = ws.read("manager-ui-token")
    if token:
        headers["X-Manager-Token"] = token
    data = json.dumps(body or {}).encode() if method == "POST" else None
    req = urllib.request.Request(ws.url() + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8") or "{}")
        except ValueError:
            return {"ok": False, "status": e.code}
    except (OSError, ValueError):
        return None


def healthy(ws: Ws) -> bool:
    r = http(ws, "GET", "/api/health", timeout=3)
    return bool(r and r.get("ok"))


def processes(ws: Ws) -> dict[str, list[int]]:
    """この作業場の管理サーバー（manager.py）・llama-server・Electron のプロセス番号。"""
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -in @('python.exe','pythonw.exe','py.exe','llama-server.exe','electron.exe') } | "
          "Select-Object ProcessId,Name,ExecutablePath,CommandLine | ConvertTo-Json -Compress")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=60, creationflags=CREATE_NO_WINDOW).stdout.strip()
        rows = json.loads(out) if out else []
    except (OSError, ValueError, subprocess.SubprocessError):
        rows = []
    if isinstance(rows, dict):
        rows = [rows]
    root = str(ws.root).lower()
    res: dict[str, list[int]] = {"manager": [], "llama-server": [], "electron": []}
    for r in rows:
        cmd = (r.get("CommandLine") or "").lower()
        exe = (r.get("ExecutablePath") or "").lower()
        name = (r.get("Name") or "").lower()
        if name.startswith("py") and str(ws.manager_py).lower() in cmd:
            res["manager"].append(int(r["ProcessId"]))
        elif name == "llama-server.exe" and (exe.startswith(root) or root in cmd):
            res["llama-server"].append(int(r["ProcessId"]))
        elif name == "electron.exe" and exe.startswith(root):
            res["electron"].append(int(r["ProcessId"]))
    return res


def find_python(ws: Ws) -> str:
    p = ws.read("python-path.txt")
    return p if p and Path(p).exists() else sys.executable


def select_model(ws: Ws, model: str) -> None:
    if not model:
        return
    r = http(ws, "POST", "/api/select-model", {"modelId": model}) or {}
    if not r.get("ok"):
        raise SystemExit(f"モデル {model} を選べません: {r.get('message', r)}")
    say(f"モデルを選びました: {r.get('message')}")


def start(ws: Ws, idle_exit: int | None, load: bool, timeout: float = 120, model: str = "") -> bool:
    """起動したら True。既に動いていたら False（何もしない）。起動できなければ例外。"""
    if healthy(ws):
        say(f"管理サーバーは既に動いています（{ws.url()}）。起動しません")
        select_model(ws, model)
        if load:
            load_model(ws)
        return False
    if not ws.manager_py.exists():
        raise SystemExit(f"作業場に manager.py がありません: {ws.manager_py}（setup-workspace.ps1 で作業場を作る）")
    (ws.run / "manager-shutdown-requested").unlink(missing_ok=True)   # 前に閉じた印があると、管理サーバーはすぐ終わる
    env = dict(os.environ)
    if idle_exit is not None:
        env["LLM_MANAGER_IDLE_EXIT_SECONDS"] = str(idle_exit)
    log = open(ws.internal / "logs" / "manager-launch.log", "a", encoding="utf-8")
    subprocess.Popen([find_python(ws), str(ws.manager_py)], cwd=str(ws.internal), env=env, stdout=log, stderr=subprocess.STDOUT,
                     stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW | DETACHED, close_fds=True)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if healthy(ws):
            say(f"管理サーバーを起動しました（{ws.url()}・{time.time() - t0:.1f} 秒）")
            select_model(ws, model)
            if load:
                load_model(ws)
            return True
        time.sleep(0.5)
    raise SystemExit(f"管理サーバーが {timeout:.0f} 秒で応答しませんでした。{ws.internal / 'logs' / 'manager.log'} を見る")


def load_model(ws: Ws) -> None:
    say("選択中のモデルを読み込みます（/api/start）…")
    r = http(ws, "POST", "/api/start", {}, timeout=1800)
    say(f"  {(r or {}).get('message', r)}")


def api_base(ws: Ws) -> str:
    s = http(ws, "GET", "/api/settings") or {}
    port = s.get("proxyPort") or (s.get("settings") or {}).get("proxyPort")
    return f"http://127.0.0.1:{port}/v1" if port else ""


def stop(ws: Ws, timeout: float = 180) -> bool:
    """止めて、この作業場のプロセスが 0 になったら True。"""
    if healthy(ws):
        r = http(ws, "POST", "/api/close", {}, timeout=30)
        say(f"停止を頼みました: {(r or {}).get('message', r)}")
    t0 = time.time()
    left: dict[str, list[int]] = {}
    while time.time() - t0 < timeout:
        left = processes(ws)
        if not any(left.values()):
            say(f"止まりました（管理サーバー・llama-server・Electron とも 0・{time.time() - t0:.0f} 秒）")
            return True
        time.sleep(2)
    say(f"⚠ {timeout:.0f} 秒たっても残っています: {left}。manager.log を見て、残ったものを止める")
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["start", "stop", "run", "status"])
    ap.add_argument("--workspace", default=str(DEFAULT_WS))
    ap.add_argument("--idle-exit", type=int, default=None)
    ap.add_argument("--load", action="store_true")
    ap.add_argument("--model", default="")
    argv = sys.argv[1:]
    cmd = argv[argv.index("--") + 1:] if "--" in argv else []
    a = ap.parse_args(argv[:argv.index("--")] if "--" in argv else argv)
    ws = Ws(Path(a.workspace))
    if a.action == "status":
        p = processes(ws)
        print(json.dumps({"healthy": healthy(ws), "url": ws.url(), "apiBase": api_base(ws) if healthy(ws) else "", "processes": p},
                         ensure_ascii=False))
        return 0
    if a.action == "start":
        start(ws, a.idle_exit, a.load, model=a.model)
        return 0
    if a.action == "stop":
        return 0 if stop(ws) else 1
    if not cmd:
        raise SystemExit("run の後ろに、-- と実行するコマンドを書く")
    window_open = bool(processes(ws)["electron"])
    start(ws, a.idle_exit, a.load, model=a.model)
    code = 1
    try:
        env = dict(os.environ, LLM_MANAGER_URL=ws.url(), LLM_API_BASE=api_base(ws))
        say(f"実行: {' '.join(cmd)}")
        code = subprocess.run(cmd, env=env).returncode
        say(f"コマンドの終了コード {code}")
    finally:
        if window_open:
            say("管理ウィンドウ（画面）が開いていたので、利用者の画面として止めません。使い終わったら画面の × で閉じてもらう")
        else:
            stop(ws)
    return code


if __name__ == "__main__":
    sys.exit(main())
