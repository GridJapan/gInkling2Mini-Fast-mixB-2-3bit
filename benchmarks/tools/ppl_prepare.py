#!/usr/bin/env python3
"""perplexity を測るためのテキスト（パブリックドメインの小説）を取って、余計なものを除いて保存する。Mac でも Windows でも動く（標準ライブラリだけ）。

  python ppl_prepare.py --out <フォルダ>
  → <フォルダ>/ja.txt（青空文庫: 芥川龍之介「羅生門」「蜘蛛の糸」。ルビ《》・入力者注［＃…］・｜ と前後の説明を除く）
    <フォルダ>/en.txt（Project Gutenberg #1661: A. C. Doyle "The Adventures of Sherlock Holmes" の本文の先頭 --en-chars 字。
                      Gutenberg の前後の説明は除く。テキストはリポジトリに入れない）
どちらも著作権の切れた作品。広く知られた作品なので、モデルが覚えている分だけ perplexity が低めに出る（2 つのモデルの比べには使える）。
測り方: llama-perplexity -m <gguf> -f ja.txt -c 512 -b 512 -ngl 99 ...（文脈 512 で区切って全部の塊の平均）
"""
from __future__ import annotations

import argparse
import io
import re
import urllib.request
import zipfile
from pathlib import Path

JA = ["https://www.aozora.gr.jp/cards/000879/files/127_ruby_150.zip", "https://www.aozora.gr.jp/cards/000879/files/92_ruby_164.zip"]
EN = ["https://gutenberg.pglaf.org/1/6/6/1661/1661-0.txt", "https://www.gutenberg.org/files/1661/1661-0.txt"]


def get(url: str) -> bytes:
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read()


def aozora(raw: bytes) -> str:
    z = zipfile.ZipFile(io.BytesIO(raw))
    t = z.read([n for n in z.namelist() if n.endswith(".txt")][0]).decode("cp932")
    t = t.replace("\r\n", "\n")
    parts = re.split(r"-{20,}\n", t)          # 先頭の題・記号の説明を除く
    body = parts[2] if len(parts) >= 3 else t
    body = body.split("\n底本：")[0]           # 末尾の底本の説明を除く
    body = re.sub(r"《[^》]*》", "", body)
    body = re.sub(r"［＃[^］]*］", "", body)
    return body.replace("｜", "").strip() + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--en-chars", type=int, default=60000)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    ja = "\n".join(aozora(get(u)) for u in JA)
    (out / "ja.txt").write_text(ja, encoding="utf-8")
    raw = None
    for u in EN:
        try:
            raw = get(u).decode("utf-8-sig")
            break
        except OSError:
            continue
    if raw is None:
        raise SystemExit("英語のテキストを取れませんでした")
    raw = raw.replace("\r\n", "\n")
    start = raw.find("To Sherlock Holmes she is always")
    body = raw[start:] if start >= 0 else raw
    body = body.split("*** END OF THE PROJECT GUTENBERG")[0]
    (out / "en.txt").write_text(body[: a.en_chars].strip() + "\n", encoding="utf-8")
    print(f"ja.txt {len(ja)} 字 / en.txt {len(body[: a.en_chars])} 字 → {out}")


if __name__ == "__main__":
    main()
