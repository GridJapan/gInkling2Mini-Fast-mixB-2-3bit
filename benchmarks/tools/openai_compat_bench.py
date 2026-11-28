#!/usr/bin/env python3
"""OpenAI 互換 API（llama-server・管理ウィンドウの API の口）の速さを、同じ条件で何回か測る。Mac でも Windows でも動く。

Python 標準ライブラリだけ。測るもの（各 --runs 回。平均・最小・最大を出す）:
  short  … 短い入力（約 30 トークン）。生成 512 トークン（ignore_eos で長さをそろえる）
  long   … 長い入力（約 4,000 トークン。決まった段落の繰り返し）。生成 128 トークン
  image  … 画像 1 枚（スクリプトの中で作る 256×256 の PNG。毎回同じ）と短い問い。生成 256 トークン
  （--only で選ぶ。既定は short,long,image。文脈を広げたモデル向けに次もある）
  long30k・long60k・long100k・long200k … 同じ段落を約 3 万・6 万・10 万・20 万トークン分つなげる。生成 128 トークン
  needle30k・needle60k・needle100k … 約 3 万・6 万・10 万トークンの繰り返しの、1 割・5 割・9 割の所に事実を 3 つ埋め、
               最後に 3 つとも答えさせる（ignore_eos なし・max_tokens 1024。答えに 3 つが入っていたかを needleFound に書く）
  回数はケースごとに「名前:回数」で変えられる（例: --only short,long,long30k:2,long100k:1）
各回で: 生成速度（timings.predicted_per_second）・入力処理速度（timings.prompt_per_second）・入力トークン数・
最初のトークンまでの時間（ストリームで最初に中身（考え・本文）が届くまで）・全体の時間。
同じ入力の繰り返しで速く見えないように cache_prompt=false にする（llama-server の機能。ほかのサーバーは無視する）。
nvidia-smi があれば（Windows・Linux の NVIDIA）、測っている間の GPU 全体の VRAM の最大も 0.2 秒ごとに記録する。
--server-port <llama-server のポート>（Windows）を付けると、そのポートで待ち受けるプロセス（llama-server）の
ワーキングセット（タスクマネージャーの「メモリ」に近い）を、測る前と、測っている間の最大で記録する（2026-11-28 に足した）。

使い方:
  python openai_compat_bench.py --base http://127.0.0.1:8230/v1 --model inkling2 --runs 3 --out result.json
  （LAN 越しなら --api-key <キー>）
  （測る前に、モデルを読み込んだ llama-server か管理ウィンドウの API の口を開いておく。手順は ../README.md）
考える設定は変えない（モデルの既定のまま）。Inkling 2 は reasoning_effort を none にすると壊れるので付けない。
"""
from __future__ import annotations

import argparse
import base64
import json
import platform
import shutil
import statistics
import struct
import subprocess
import threading
import time
import urllib.request
import zlib

SHORT_PROMPT = "日本の四季について、春・夏・秋・冬の特徴をそれぞれ詳しく説明してください。"
LONG_PARAGRAPH = ("ローカルLLMの速さは、入力を読む速さと、答えを書く速さの二つに分けて測る。入力を読む速さは、文脈が長いほど効いてくる。"
                  "答えを書く速さは、一つずつトークンを作る速さで、メモリの帯域に強く左右される。")
LONG_REPEAT = 40
LONG_QUESTION = "\n\n上の文章は同じ段落のくり返しです。段落の内容を一文で要約してください。"
LONG_TOKENS_PER_REPEAT = 86  # Inkling のトークナイザで 1 段落 約 86 トークン（40 回で 3,447）
NEEDLES = [("合言葉", "みかん色のペンギン"), ("金庫の番号", "4729"), ("集合場所", "三番目の灯台")]
NEEDLE_QUESTION = "\n\n上の文章の中に、くり返しの段落とは別の文が 3 つ埋めてあります。合言葉・金庫の番号・集合場所をそれぞれ答えてください。"


def long_text(tokens: int) -> str:
    return LONG_PARAGRAPH * max(1, tokens // LONG_TOKENS_PER_REPEAT)


def needle_text(tokens: int) -> str:
    n = max(10, tokens // LONG_TOKENS_PER_REPEAT)
    parts = [LONG_PARAGRAPH] * n
    for (label, value), frac in zip(NEEDLES, (0.1, 0.5, 0.9)):
        parts.insert(int(n * frac), f"（メモ: {label}は「{value}」です。）")
    return "".join(parts) + NEEDLE_QUESTION


IMAGE_PROMPT = "この画像に何が描かれていますか？色と形を短く説明してください。"


def make_png() -> bytes:
    """256×256: 上半分が青、下半分が白。中央に赤い丸、左下に緑の四角（毎回同じ）。"""
    w = h = 256
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        for x in range(w):
            if (x - 128) ** 2 + (y - 110) ** 2 < 50 ** 2:
                px = (220, 30, 30)
            elif 20 <= x < 80 and 180 <= y < 240:
                px = (30, 160, 60)
            elif y < 128:
                px = (40, 90, 220)
            else:
                px = (245, 245, 245)
            rows += bytes(px)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b""))


class VramSampler:
    """nvidia-smi で GPU 全体の VRAM 使用量（MiB）を 0.2 秒ごとに読み、最大を覚える。"""
    def __init__(self) -> None:
        self.exe = shutil.which("nvidia-smi")
        self.peak = 0
        self._stop = threading.Event()
        self._thread = None

    def read(self) -> int:
        if not self.exe:
            return 0
        try:
            out = subprocess.run([self.exe, "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            return int(float(out.strip().splitlines()[0]))
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            return 0

    def __enter__(self):
        if self.exe:
            def loop() -> None:
                while not self._stop.is_set():
                    self.peak = max(self.peak, self.read())
                    self._stop.wait(0.2)
            self._thread = threading.Thread(target=loop, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)


class RamSampler:
    """Windows: ポートで待ち受けるプロセスのワーキングセット（MiB）を 1 秒ごとに読み、最大を覚える。"""
    def __init__(self, port: int) -> None:
        self.port, self.pid, self.peak = port, 0, 0
        self._stop = threading.Event()
        self._thread = None

    def find_pid(self) -> int:
        try:
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        except (OSError, subprocess.SubprocessError):
            return 0
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[3] == "LISTENING" and parts[1].endswith(f":{self.port}"):
                return int(parts[4])
        return 0

    def read(self) -> int:
        if platform.system() != "Windows" or not self.port:
            return 0
        import ctypes
        from ctypes import wintypes

        class Mem(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "a", "b", "c", "d", "e", "f", "g")]
        if not self.pid:
            self.pid = self.find_pid()
        k32 = ctypes.WinDLL("kernel32")
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x1000, False, self.pid)
        if not h:
            return 0
        try:
            m = Mem()
            m.cb = ctypes.sizeof(Mem)
            return int(m.WorkingSetSize // 1048576) if ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(h), ctypes.byref(m), m.cb) else 0
        finally:
            k32.CloseHandle(wintypes.HANDLE(h))

    def __enter__(self):
        def loop() -> None:
            while not self._stop.is_set():
                self.peak = max(self.peak, self.read())
                self._stop.wait(1.0)
        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)


def stream_chat(base: str, key: str, body: dict) -> dict:
    """ストリームで送り、最初の中身までの時間と、最後の timings を返す。"""
    body = {**body, "stream": True, "cache_prompt": False, "temperature": 0, "seed": 1}
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", json.dumps(body, ensure_ascii=False).encode("utf-8"), headers)
    t0 = time.perf_counter()
    first = None
    timings: dict = {}
    content = reasoning = ""
    with urllib.request.urlopen(req, timeout=1800) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except ValueError:
                continue
            if obj.get("timings"):
                timings = obj["timings"]
            for ch in obj.get("choices") or []:
                delta = ch.get("delta") or {}
                piece = (delta.get("content") or "") + (delta.get("reasoning_content") or "")
                if piece and first is None:
                    first = time.perf_counter() - t0
                content += delta.get("content") or ""
                reasoning += delta.get("reasoning_content") or ""
    return {"ttftSeconds": first, "totalSeconds": time.perf_counter() - t0,
            "genTokPerSec": timings.get("predicted_per_second"), "genTokens": timings.get("predicted_n"),
            "prefillTokPerSec": timings.get("prompt_per_second"), "promptTokens": timings.get("prompt_n"),
            "contentHead": content[:80], "reasoningChars": len(reasoning), "content": content}


def summarize(values: list) -> dict:
    xs = [float(v) for v in values if isinstance(v, (int, float))]
    if not xs:
        return {}
    return {"mean": round(statistics.mean(xs), 2), "min": round(min(xs), 2), "max": round(max(xs), 2), "n": len(xs)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8230/v1")
    ap.add_argument("--model", default="inkling2")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--only", default="short,long,image", help="short,long,image,long30k,long100k,long200k,needle100k（名前:回数 で回数を変える）")
    ap.add_argument("--out", default="")
    ap.add_argument("--server-port", type=int, default=0, help="Windows: llama-server のポート。ワーキングセットを記録する")
    a = ap.parse_args()

    png = "data:image/png;base64," + base64.b64encode(make_png()).decode()
    cases = {
        "short": {"messages": [{"role": "user", "content": SHORT_PROMPT}], "max_tokens": 512, "ignore_eos": True},
        "long": {"messages": [{"role": "user", "content": LONG_PARAGRAPH * LONG_REPEAT + LONG_QUESTION}], "max_tokens": 128, "ignore_eos": True},
        "image": {"messages": [{"role": "user", "content": [{"type": "text", "text": IMAGE_PROMPT},
                                                             {"type": "image_url", "image_url": {"url": png}}]}], "max_tokens": 256, "ignore_eos": True},
    }
    for label, tokens in (("long30k", 30000), ("long60k", 60000), ("long100k", 100000), ("long200k", 200000)):
        cases[label] = {"messages": [{"role": "user", "content": long_text(tokens) + LONG_QUESTION}], "max_tokens": 128, "ignore_eos": True}
    for label, tokens in (("needle30k", 30000), ("needle60k", 60000), ("needle100k", 100000)):
        cases[label] = {"messages": [{"role": "user", "content": needle_text(tokens)}], "max_tokens": 1024}
    # 1 回、捨てる（読み込みの直後の初回は遅いことがある。待機中ならここでモデルが読み込まれる）
    stream_chat(a.base, a.api_key, {"model": a.model, "messages": [{"role": "user", "content": "こんにちは"}], "max_tokens": 16})
    sampler = VramSampler()
    idle_vram = sampler.read()
    ram = RamSampler(a.server_port)
    idle_ram = ram.read()
    result = {"date": time.strftime("%Y-%m-%d %H:%M"), "host": platform.platform(), "base": a.base, "model": a.model,
              "runs": a.runs, "vramAfterLoadMiB": idle_vram or None, "serverRamAfterLoadMiB": idle_ram or None, "cases": {}}
    with sampler, ram:
        for item in [x.strip() for x in a.only.split(",") if x.strip()]:
            name, _, count = item.partition(":")
            if name not in cases:
                continue
            rows = []
            for i in range(int(count) if count.isdigit() else a.runs):
                r = stream_chat(a.base, a.api_key, {"model": a.model, **cases[name]})
                if name.startswith("needle"):
                    r["needleFound"] = [v for _, v in NEEDLES if v in r["content"]]
                    r["answer"] = r["content"][-400:]
                    print(f"{name}: 見つけた事実 {len(r['needleFound'])}/{len(NEEDLES)} {r['needleFound']} 答え: {r['answer']!r}", flush=True)
                rows.append(r)
                print(f"{name} {i + 1}: 生成 {r['genTokPerSec'] or 0:.1f} tok/s（{r['genTokens']}）・入力 {r['prefillTokPerSec'] or 0:.1f} tok/s"
                      f"（{r['promptTokens']}）・最初のトークン {r['ttftSeconds'] or 0:.2f} 秒・全体 {r['totalSeconds']:.1f} 秒", flush=True)
            for r in rows:
                if not name.startswith("needle"):
                    r.pop("content", None)
            result["cases"][name] = {
                "runs": rows,
                "genTokPerSec": summarize([r["genTokPerSec"] for r in rows]),
                "prefillTokPerSec": summarize([r["prefillTokPerSec"] for r in rows]),
                "promptTokens": summarize([r["promptTokens"] for r in rows]),
                "ttftSeconds": summarize([r["ttftSeconds"] for r in rows]),
                "totalSeconds": summarize([r["totalSeconds"] for r in rows]),
            }
    result["vramPeakMiB"] = sampler.peak or None
    result["serverRamPeakMiB"] = ram.peak or None
    print("\n| 測定 | 生成 tok/s 平均（幅） | 入力 tok/s 平均（幅） | 入力トークン | 最初のトークン 秒 平均（幅） | 全体 秒 平均 |")
    print("|---|---|---|---:|---|---:|")
    for name, c in result["cases"].items():
        g, p, f, t = c["genTokPerSec"], c["prefillTokPerSec"], c["ttftSeconds"], c["totalSeconds"]
        print(f"| {name} | {g.get('mean')}（{g.get('min')}〜{g.get('max')}） | {p.get('mean')}（{p.get('min')}〜{p.get('max')}） | "
              f"{c['promptTokens'].get('mean')} | {f.get('mean')}（{f.get('min')}〜{f.get('max')}） | {t.get('mean')} |")
    if result["vramPeakMiB"]:
        print(f"\nVRAM（GPU 全体）: 測る前 {idle_vram} MiB・測っている間の最大 {result['vramPeakMiB']} MiB")
    if result["serverRamPeakMiB"]:
        print(f"llama-server のワーキングセット: 測る前 {idle_ram} MiB・測っている間の最大 {result['serverRamPeakMiB']} MiB")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
