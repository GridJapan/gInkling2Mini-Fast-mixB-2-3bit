#!/usr/bin/env python3
"""quality_eval.py の画像の問題に使う PNG を作る（Pillow が要る。作った PNG はリポジトリに入れてあるので、ふつうは流さなくてよい）。

  python make_quality_images.py [--out data/quality_suite/images]
日本語の文字の画像は、Windows の MS ゴシック（msgothic.ttc）か Mac のヒラギノ角ゴを使う（どちらも無ければその画像を飛ばす）。
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS_JA = [r"C:\Windows\Fonts\msgothic.ttc", "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc"]
FONTS_EN = [r"C:\Windows\Fonts\arialbd.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"]


def font(cands: list[str], size: int):
    for p in cands:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "data" / "quality_suite" / "images"))
    out = Path(ap.parse_args().out)
    out.mkdir(parents=True, exist_ok=True)

    # i01: 白地に赤い丸 3 つ
    im = Image.new("RGB", (384, 256), "white"); d = ImageDraw.Draw(im)
    for cx in (70, 192, 314):
        d.ellipse((cx - 45, 83, cx + 45, 173), fill=(220, 30, 30))
    im.save(out / "i01_three_red_circles.png")

    # i02: 青い三角形と黄色の四角形
    im = Image.new("RGB", (384, 256), "white"); d = ImageDraw.Draw(im)
    d.polygon([(90, 40), (20, 210), (160, 210)], fill=(30, 70, 220))
    d.rectangle((230, 60, 360, 190), fill=(240, 200, 20))
    im.save(out / "i02_blue_triangle_yellow_square.png")

    # i03: 英数字 HELLO 2026
    f = font(FONTS_EN, 56)
    im = Image.new("RGB", (448, 160), "white"); d = ImageDraw.Draw(im)
    d.text((30, 45), "HELLO 2026", fill="black", font=f or ImageFont.load_default(size=56))
    im.save(out / "i03_text_hello_2026.png")

    # i04: 緑の四角 5 つと赤い四角 2 つ
    im = Image.new("RGB", (448, 224), "white"); d = ImageDraw.Draw(im)
    for i, x in enumerate((20, 105, 190, 275, 360)):
        d.rectangle((x, 30, x + 60, 90), fill=(30, 160, 60))
    for x in (105, 275):
        d.rectangle((x, 130, x + 60, 190), fill=(220, 30, 30))
    im.save(out / "i04_five_green_two_red_squares.png")

    # i05: 日本語の文字「東京駅」
    f = font(FONTS_JA, 72)
    if f:
        im = Image.new("RGB", (384, 160), "white"); d = ImageDraw.Draw(im)
        d.text((80, 40), "東京駅", fill="black", font=f)
        im.save(out / "i05_text_tokyo_station.png")

    # i06: 計算式 7 + 5 = ?
    f = font(FONTS_EN, 64)
    im = Image.new("RGB", (384, 160), "white"); d = ImageDraw.Draw(im)
    d.text((60, 40), "7 + 5 = ?", fill="black", font=f or ImageFont.load_default(size=64))
    im.save(out / "i06_math_7_plus_5.png")
    print("written to", out)


if __name__ == "__main__":
    main()
