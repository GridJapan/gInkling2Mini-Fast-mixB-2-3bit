#!/usr/bin/env python3
"""OpenAI 互換 API（llama-server・管理ウィンドウの API の口）のモデルの「答えの質」を、自作の問題で機械的に採点する。Mac でも Windows でも動く。

Python 標準ライブラリだけ（コードの問題の採点に、同じ Python を子プロセスで使う）。問題は ../data/quality_suite/ の JSON と PNG。
  code     … 小さな Python の関数 20 問。答えの最後の ```python ブロックを取り出し、assert のテストを実行（1 問 10 秒まで）
  ja       … 日本語の読解・知識・算数 30 問。最後の「答え: 」の後ろを比べる
  instruct … 形式の指定 10 問（JSON・行数・使ってはいけない字 など）
  image    … 画像 6 問（色・形・数・文字の読み取り）。画像に対応したモデルだけ
  code_hard・math_hard … 難しめのコード 10 問・算数 10 問（code・ja と同じ採点。--only で名前を書いたときだけ）
  needle   … 約 --needle-tokens トークン（既定 60,000）の作り話の記録の、5%・25%・50%・75%・95% の所に別々の事実を 1 つ埋め、
              その事実だけを問う（5 回。それぞれ別の依頼）
すべて temperature 0・seed 1（--seed）・考える設定はモデルの既定のまま（reasoning_effort などは送らない）。max_tokens は --max-tokens（既定 8192。needle は --needle-max-tokens 既定 4096）。
各問の: 正誤・本文・考えた部分の文字数・生成トークン数・秒・終わり方（finish_reason）を --out の JSON に残す。

使い方:
  python quality_eval.py --base http://127.0.0.1:8232/v1 --model inkling2_mixb --only code,ja,instruct,image,needle --out result.json
  （測る前に、モデルを読み込んだ llama-server か管理ウィンドウの API の口を開いておく。手順は ../README.md）
  --rescore result.json … 生成をやり直さず、保存した本文で採点だけをやり直す（採点の決まりを直したとき）
"""
from __future__ import annotations

import argparse
import base64
import json
import random
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.request
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent / "data" / "quality_suite"


# ---------- API ----------
def chat(base: str, key: str, body: dict, timeout: float = 3600) -> dict:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions",
                                 json.dumps({**body, "stream": True}, ensure_ascii=False).encode(), headers)
    content = reasoning = ""
    timings: dict = {}
    finish = None
    t0 = time.perf_counter()
    first = None
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                continue
            try:
                obj = json.loads(line[5:])
            except ValueError:
                continue
            timings = obj.get("timings") or timings
            for ch in obj.get("choices") or []:
                d = ch.get("delta") or {}
                c, rc = d.get("content") or "", d.get("reasoning_content") or ""
                if (c or rc) and first is None:
                    first = time.perf_counter() - t0
                content += c
                reasoning += rc
                finish = ch.get("finish_reason") or finish
    return {"content": content, "reasoning": reasoning, "finish": finish, "seconds": round(time.perf_counter() - t0, 2),
            "firstTokenSeconds": round(first, 2) if first else None,
            "promptTokens": timings.get("prompt_n"), "completionTokens": timings.get("predicted_n"),
            "genTps": round(timings.get("predicted_per_second") or 0, 1), "promptTps": round(timings.get("prompt_per_second") or 0, 1)}


def norm(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)).lower()


# ---------- 採点 ----------
def grade_code(p: dict, content: str) -> tuple[bool, str]:
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", content, re.S)
    code = blocks[-1] if blocks else content
    src = code + "\n\n" + "\n".join(p["tests"]) + "\nprint('ALL_OK')\n"
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.py"
        f.write_text(src, encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, "-I", str(f)], cwd=td, capture_output=True, text=True, timeout=10,
                               encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            return False, "timeout"
    ok = r.returncode == 0 and "ALL_OK" in r.stdout
    return ok, "" if ok else (r.stderr.strip().splitlines() or ["?"])[-1][:200]


def grade_ja(p: dict, content: str) -> tuple[bool, str]:
    m = re.findall(r"答え\s*[:：]\s*(.+)", content)
    ans = m[-1] if m else (content.strip().splitlines() or [""])[-1]
    ans = re.sub(r"[*`「」『』。．.]", "", ans)
    a = norm(ans)
    if p.get("numeric"):
        nums = re.findall(r"-?\d+(?:/\d+)?", a.replace(",", ""))
        ok = bool(nums) and nums[0] in [norm(x) for x in p["accept"]]
    else:
        ok = a in [norm(x) for x in p["accept"]]
    return ok, ans.strip()[:80]


def strip_body(content: str) -> str:
    return content.strip()


def grade_instruct(p: dict, content: str) -> tuple[bool, str]:
    c = p["check"]
    t = c["type"]
    s = strip_body(content)
    lines = [l for l in s.splitlines() if l.strip()]
    try:
        if t == "json_array_of_str":
            v = json.loads(s)
            return isinstance(v, list) and len(v) == c["len"] and all(isinstance(x, str) for x in v), ""
        if t == "json_object_keys":
            v = json.loads(s)
            if not isinstance(v, dict) or set(v) != set(c["keys"]):
                return False, f"keys={list(v) if isinstance(v, dict) else type(v).__name__}"
            ok = isinstance(v["name"], str) and isinstance(v["age"], int) and not isinstance(v["age"], bool) \
                and isinstance(v["hobbies"], list) and len(v["hobbies"]) == 2 and all(isinstance(x, str) for x in v["hobbies"])
            return ok, ""
    except ValueError as e:
        return False, f"json: {e}"[:120]
    if t == "line_count":
        return len(lines) == c["n"] and len(s.splitlines()) == c["n"], f"lines={len(s.splitlines())}"
    if t == "no_substr_and_sentences":
        n = len(re.findall(r"[。！？!?]", s))
        return c["forbidden"] not in s and n == c["sentences"], f"forbidden={c['forbidden'] in s} sentences={n}"
    if t == "upper_contains":
        letters = [ch for ch in s if ch.isalpha()]
        return bool(letters) and all(ch.isupper() for ch in letters) and c["must"] in s, ""
    if t == "bullets":
        return len(lines) == c["n"] and all(l.startswith(c["prefix"]) for l in lines), f"lines={len(lines)}"
    if t == "max_chars":
        return 0 < len(s) <= c["max"] and "\n" not in s, f"chars={len(s)}"
    if t == "start_end":
        return s.startswith(c["start"]) and s.endswith(c["end"]) and c["must"] in unicodedata.normalize("NFKC", s) \
            and len(lines) == 1, ""
    if t == "substr_count":
        return s.count(c["substr"]) == c["n"], f"count={s.count(c['substr'])}"
    if t == "csv":
        ok = len(lines) == c["rows"] and len(s.splitlines()) == c["rows"] and lines[0].strip() == c["header"] \
            and all(l.count(",") == 1 for l in lines)
        return ok, f"lines={len(s.splitlines())}"
    return False, f"unknown check {t}"


def grade_image(p: dict, content: str) -> tuple[bool, str]:
    a = norm(content)
    ok = all(any(norm(w) in a for w in group) for group in p["all"]) and not any(norm(w) in a for w in p.get("none", []))
    return ok, content.strip()[:80]


# ---------- needle ----------
NEEDLES = [
    (0.05, "倉庫の鍵の番号は「5831」です。", "倉庫の鍵の番号は何ですか？", ["5831"]),
    (0.25, "新しい図書館の館長の名前は「白石琴音」です。", "新しい図書館の館長の名前は何ですか？", ["白石琴音", "白石 琴音"]),
    (0.50, "秋祭りで子どもたちに配るお菓子は「ゆず大福」です。", "秋祭りで子どもたちに配るお菓子は何ですか？", ["ゆず大福"]),
    (0.75, "港に新しく来た船の名前は「あかつき丸」です。", "港に新しく来た船の名前は何ですか？", ["あかつき丸"]),
    (0.95, "見張り小屋の合言葉は「青いきつね」です。", "見張り小屋の合言葉は何ですか？", ["青いきつね"]),
]
CHARS_PER_TOKEN = 1.15  # 下の作り話の記録を Inkling 2 のトークナイザ（llama-server の /tokenize）で数えた値（2026-11-28: 85,697 字 = 74,501 トークン）


def haystack_entries(n: int) -> list[str]:
    rnd = random.Random(42)
    weather = ["晴れ", "曇り", "小雨", "霧", "強い風", "にわか雨", "快晴", "薄曇り"]
    who = ["パン屋の主人", "郵便配達の青年", "漁師の親子", "小学校の先生", "八百屋のおかみさん", "灯台の見習い", "大工の棟梁", "役場の係長"]
    place = ["港の桟橋", "駅前の広場", "丘の上の畑", "古い神社", "川沿いの道", "市場の通り", "町の公民館", "北の浜辺"]
    act = ["網の手入れをしていた", "新しい看板を立てた", "子どもたちに昔話をした", "壊れた柵を直した", "野菜を並べていた",
           "古い写真を整理した", "近所の人と将棋をさした", "雨どいの掃除をした", "ほうきで落ち葉を集めた", "手紙を読み返していた"]
    note = ["夕方には空が赤く染まった。", "夜は虫の声がにぎやかだった。", "昼すぎに小さな地震があったが、被害はなかった。",
            "市場ではかぼちゃがよく売れた。", "沖に漁船が三隻見えた。", "停電が少しのあいだ起きた。", "町内放送で落とし物の知らせがあった。",
            "隣町からの客が何人か来た。"]
    out = []
    for i in range(1, n + 1):
        out.append(f"{i}日目。天気は{rnd.choice(weather)}で、気温は{rnd.randint(3, 31)}度だった。{rnd.choice(who)}が"
                   f"{rnd.choice(place)}で{rnd.choice(act)}。{rnd.choice(note)}\n")
    return out


def needle_prompt(tokens: int, idx: int) -> str:
    sample = haystack_entries(400)
    per = sum(map(len, sample)) / len(sample) / CHARS_PER_TOKEN
    n = max(20, int(tokens / per))
    entries = haystack_entries(n)
    frac, fact, _, _ = NEEDLES[idx]
    entries.insert(int(n * frac), f"（メモ: {fact}）\n")
    q = NEEDLES[idx][2]
    return ("次の文章は、ある港町の毎日の記録です。\n\n" + "".join(entries)
            + f"\n\n上の記録によると、{q}記録に書かれているとおりに、答えだけを短く書いてください。")


def grade_needle(idx: int, content: str) -> tuple[bool, str]:
    a = norm(content)
    return any(norm(x) in a for x in NEEDLES[idx][3]), content.strip()[:80]


# ---------- 実行 ----------
def load(name: str) -> dict:
    return json.loads((SUITE / f"{name}.json").read_text(encoding="utf-8"))


def build_items(only: list[str], needle_tokens: int) -> list[dict]:
    items = []
    if "code" in only:
        s = load("code")
        items += [{"kind": "code", "id": p["id"], "p": p, "messages": [{"role": "user", "content": s["instruction"] + p["prompt"]}]}
                  for p in s["problems"]]
    if "ja" in only:
        s = load("ja_short")
        items += [{"kind": "ja", "id": p["id"], "p": p, "messages": [{"role": "user", "content": s["instruction"] + p["prompt"]}]}
                  for p in s["problems"]]
    for kind, name in (("code_hard", "code_hard"), ("math_hard", "math_hard")):
        if kind in only:
            s = load(name)
            items += [{"kind": kind, "id": p["id"], "p": p, "messages": [{"role": "user", "content": s["instruction"] + p["prompt"]}]}
                      for p in s["problems"]]
    if "instruct" in only:
        items += [{"kind": "instruct", "id": p["id"], "p": p, "messages": [{"role": "user", "content": p["prompt"]}]}
                  for p in load("instruct")["problems"]]
    if "image" in only:
        for p in load("images")["problems"]:
            f = SUITE / p["file"]
            if not f.exists():
                continue
            url = "data:image/png;base64," + base64.b64encode(f.read_bytes()).decode()
            items.append({"kind": "image", "id": p["id"], "p": p, "messages": [{"role": "user", "content": [
                {"type": "text", "text": p["prompt"]}, {"type": "image_url", "image_url": {"url": url}}]}]})
    if "needle" in only:
        for i in range(len(NEEDLES)):
            items.append({"kind": "needle", "id": f"needle_{int(NEEDLES[i][0] * 100):02d}pct", "p": {"idx": i},
                          "messages": [{"role": "user", "content": needle_prompt(needle_tokens, i)}]})
    return items


def grade(kind: str, p: dict, content: str) -> tuple[bool, str]:
    return {"code": grade_code, "code_hard": grade_code, "ja": grade_ja, "math_hard": grade_ja,
            "instruct": grade_instruct, "image": grade_image}[kind](p, content) \
        if kind != "needle" else grade_needle(p["idx"], content)


def summarize(results: list[dict]) -> dict:
    out = {}
    for kind in dict.fromkeys(r["kind"] for r in results):
        rs = [r for r in results if r["kind"] == kind]
        out[kind] = {"correct": sum(r["correct"] for r in rs), "total": len(rs),
                     "reasoningCharsMean": round(sum(r["reasoningChars"] for r in rs) / len(rs)),
                     "completionTokensMean": round(sum(r.get("completionTokens") or 0 for r in rs) / len(rs)),
                     "secondsTotal": round(sum(r["seconds"] for r in rs), 1),
                     "hitMaxTokens": sum(1 for r in rs if r.get("finish") == "length")}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8232/v1")
    ap.add_argument("--model", default="")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--only", default="code,ja,instruct,image,needle")
    ap.add_argument("--max-tokens", type=int, default=8192)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--needle-tokens", type=int, default=60000)
    ap.add_argument("--needle-max-tokens", type=int, default=4096, help="needle の max_tokens（入力 6 万＋これが文脈 65,536 に入るように）")
    ap.add_argument("--label", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--rescore", default="")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if a.rescore:
        d = json.loads(Path(a.rescore).read_text(encoding="utf-8"))
        probs = {}
        for name, kind in (("code", "code"), ("ja_short", "ja"), ("instruct", "instruct"), ("images", "image"),
                           ("code_hard", "code_hard"), ("math_hard", "math_hard")):
            probs.update({(kind, p["id"]): p for p in load(name)["problems"]})
        for r in d["results"]:
            p = probs.get((r["kind"], r["id"]), {"idx": next((i for i, n in enumerate(NEEDLES) if r["id"] == f"needle_{int(n[0] * 100):02d}pct"), 0)})
            r["correct"], r["detail"] = grade(r["kind"], p, r["content"])
        d["summary"] = summarize(d["results"])
        Path(a.out or a.rescore).write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(d["summary"], ensure_ascii=False, indent=1))
        return

    only = [x.strip() for x in a.only.split(",") if x.strip()]
    items = build_items(only, a.needle_tokens)
    results = []
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    for it in items:
        mt = min(a.max_tokens, a.needle_max_tokens) if it["kind"] == "needle" else a.max_tokens
        body = {"model": a.model, "messages": it["messages"], "max_tokens": mt, "temperature": 0, "seed": a.seed}
        try:
            r = chat(a.base, a.api_key, body)
        except Exception as e:  # noqa: BLE001  1 問の失敗で全体を止めない
            r = {"content": "", "reasoning": "", "finish": f"error: {e}", "seconds": 0}
        ok, detail = grade(it["kind"], it["p"], r["content"])
        rec = {"kind": it["kind"], "id": it["id"], "correct": ok, "detail": detail, "reasoningChars": len(r["reasoning"]),
               **{k: v for k, v in r.items() if k != "reasoning"}, "reasoningTail": r["reasoning"][-300:]}
        results.append(rec)
        print(f"{time.strftime('%H:%M:%S')} {it['kind']:8s} {it['id']:22s} {'OK ' if ok else 'NG '} "
              f"think={rec['reasoningChars']:5d}字 gen={r.get('completionTokens')} {r['seconds']:6.1f}s {r.get('finish')} | {detail[:60]!r}",
              flush=True)
        if a.out:
            Path(a.out).write_text(json.dumps({"label": a.label, "model": a.model, "base": a.base, "started": started,
                                               "params": {"temperature": 0, "seed": a.seed, "max_tokens": a.max_tokens,
                                                          "needleTokens": a.needle_tokens, "needleMaxTokens": a.needle_max_tokens},
                                               "summary": summarize(results), "results": results},
                                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summarize(results), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
