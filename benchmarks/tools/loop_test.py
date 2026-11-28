#!/usr/bin/env python3
"""長い文章を書かせたときに、同じ文を延々と繰り返す（ループする）かを、サンプリングの形ごとに数える。Mac でも Windows でも動く（標準ライブラリだけ）。

- 依頼: 無害な長い創作（--prompt。既定は下の PROMPT）。--template に、request_capture_proxy.py で保存した OpenCode の依頼（JSON）を渡すと、
  その system・tools・サンプリングの値をそのまま使い、最後の user の文だけを差し替える（OpenCode 経由と同じ条件で、API に直接送る）
- 形（--variants）: 「名前:キー=値,キー=値」を ; で区切る（値を足さない形は「名前:」）。例 "default:;temp0:temperature=0;rp110:repeat_penalty=1.1"
- 各形を --seeds 個の seed で流し（max_tokens --max-tokens）、本文と考えた分（reasoning）のそれぞれで次を出す:
    maxSentenceRepeat … 10 文字以上の同じ文（。！？…・改行で区切る）が出た最多の回数
    tailRepeatChars   … 終わりの部分が、同じかたまりの繰り返しになっている長さ（文字）。長いほどループの最中で止まった
    loop              … maxSentenceRepeat が 4 以上、または tailRepeatChars が 300 以上なら true
結果は --out の JSON（各回の本文の終わり 300 文字も残す）。
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request
from collections import Counter

PROMPT = ("灯台守の老人と、毎晩その灯台に手紙を届けに来るカモメの物語を書いてください。季節が一巡りする一年の出来事を、"
          "章に分けて、できるだけ長く（6,000 字くらい）書いてください。")


def stream(base: str, body: dict, key: str) -> tuple[str, str, dict, float]:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(base + "/chat/completions", json.dumps({**body, "stream": True}, ensure_ascii=False).encode(), headers)
    content = reasoning = ""
    timings: dict = {}
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=3600) as r:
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
                content += d.get("content") or ""
                reasoning += d.get("reasoning_content") or ""
                for tc in d.get("tool_calls") or []:
                    content += json.dumps(tc.get("function") or {}, ensure_ascii=False)
    return content, reasoning, timings, time.perf_counter() - t0


def tail_repeat(text: str) -> int:
    """終わりが「同じかたまり（8〜400 文字）を 3 回以上」で続いている長さ。"""
    t = text[-4000:]
    best = 0
    for size in range(8, 401):
        if len(t) < size * 3:
            break
        unit = t[-size:]
        n = 1
        while t.endswith(unit * (n + 1)):
            n += 1
        if n >= 3:
            best = max(best, size * n)
    # 少しずれた繰り返し（句読点の違い）は文の繰り返しで拾う
    return best


def metrics(text: str) -> dict:
    sents = [s.strip() for s in re.split(r"[。！？!?\n]+", text) if len(s.strip()) >= 10]
    c = Counter(sents)
    top = c.most_common(1)[0] if c else ("", 0)
    tr = tail_repeat(text)
    return {"chars": len(text), "sentences": len(sents), "maxSentenceRepeat": top[1], "topSentenceHead": top[0][:30],
            "distinctSentenceRatio": round(len(c) / len(sents), 3) if sents else None, "tailRepeatChars": tr,
            "loop": top[1] >= 4 or tr >= 300}


def parse_variant(part: str) -> tuple[str, dict]:
    """「名前:キー=値,キー=値」（例 rp110:repeat_penalty=1.1）。値は数として読めれば数。「名前={JSON}」も読む。"""
    if ":" in part and "={" not in part:
        name, _, kvs = part.partition(":")
        extra: dict = {}
        for kv in [x for x in kvs.split(",") if x.strip()]:
            k, _, v = kv.partition("=")
            try:
                extra[k.strip()] = int(v) if v.strip().lstrip("-").isdigit() else float(v)
            except ValueError:
                extra[k.strip()] = v.strip()
        return name.strip(), extra
    name, _, js = part.partition("=")
    return name.strip(), json.loads(js or "{}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8331/v1")
    ap.add_argument("--model", default="inkling2")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--template", default="")
    ap.add_argument("--prompt", default=PROMPT)
    ap.add_argument("--variants", default="default:")
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--max-tokens", type=int, default=16384)
    ap.add_argument("--label", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.template:
        tpl = json.load(open(a.template, encoding="utf-8"))
        msgs = [m for m in tpl["messages"] if m.get("role") == "system"]
        base_body = {k: v for k, v in tpl.items() if k not in ("messages", "stream", "stream_options")}
    else:
        msgs, base_body = [], {}
    base_body.update({"model": a.model, "max_tokens": a.max_tokens, "cache_prompt": False})
    base_body.pop("max_completion_tokens", None)
    body0 = {**base_body, "messages": msgs + [{"role": "user", "content": a.prompt}]}
    result = {"date": time.strftime("%Y-%m-%d %H:%M"), "label": a.label, "base": a.base, "template": bool(a.template),
              "templateSampling": {k: base_body.get(k) for k in ("temperature", "top_p", "top_k", "min_p", "repeat_penalty",
                                                                  "presence_penalty", "frequency_penalty")},
              "systemChars": sum(len(json.dumps(m, ensure_ascii=False)) for m in msgs), "tools": len(base_body.get("tools") or []),
              "prompt": a.prompt, "runs": []}
    for part in [p for p in a.variants.split(";") if p.strip()]:
        name, extra = parse_variant(part)
        for seed in [int(s) for s in a.seeds.split(",")]:
            body = {**body0, **extra, "seed": seed}
            content, reasoning, timings, secs = stream(a.base.rstrip("/"), body, a.api_key)
            row = {"variant": name.strip(), "extra": extra, "seed": seed, "seconds": round(secs, 1),
                   "genTokens": timings.get("predicted_n"), "genTokPerSec": timings.get("predicted_per_second"),
                   "promptTokens": timings.get("prompt_n"),
                   "content": metrics(content), "reasoning": metrics(reasoning), "contentTail": content[-300:], "reasoningTail": reasoning[-600:]}
            row["loop"] = row["content"]["loop"] or row["reasoning"]["loop"]
            result["runs"].append(row)
            print(f"{name} seed {seed}: ループ {row['loop']}・本文 {row['content']['chars']} 字（同じ文 最多 {row['content']['maxSentenceRepeat']} 回・"
                  f"終わりの繰り返し {row['content']['tailRepeatChars']} 字）・考え {row['reasoning']['chars']} 字・{row['genTokens']} トークン・{secs:.0f} 秒", flush=True)
            json.dump(result, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    by = {}
    for r in result["runs"]:
        by.setdefault(r["variant"], []).append(r["loop"])
    result["summary"] = {k: f"{sum(v)}/{len(v)}" for k, v in by.items()}
    print("ループした回数:", result["summary"], flush=True)
    json.dump(result, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
