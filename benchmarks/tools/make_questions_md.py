"""benchmarks/data/quality_suite の問題と、data/quality の採点結果から、91 問の一覧 benchmarks/QUESTIONS.md を作る。

  python benchmarks/tools/make_questions_md.py

合否の印: ○＝正解 / ✕＝答えを出したが不正解 / ⏹＝考える部分が上限（max_tokens）で切れて答えが無い
"""
import importlib.util
import json
import pathlib

B = pathlib.Path(__file__).resolve().parents[1]
SUITE = B / "data" / "quality_suite"
Q = B / "data" / "quality"

spec = importlib.util.spec_from_file_location("quality_eval", B / "tools" / "quality_eval.py")
qe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qe)


def load(name):
    return json.loads((SUITE / f"{name}.json").read_text(encoding="utf-8"))


def results(*files):
    out = {}
    for f in files:
        for r in json.loads((Q / f).read_text(encoding="utf-8"))["results"]:
            out[(r["kind"], r["id"])] = r
    return out


AD = results("quality_ad.json", "quality_hard_ad.json")
MX = results("quality_mixb.json", "quality_hard_mixb.json")


def mark(r):
    if r is None:
        return "—"
    if r["correct"] is True or r["correct"] == "True":
        return "○"
    return "⏹" if r.get("finish") == "length" else "✕"


def cell(s, n=None):
    s = str(s).replace("|", "\\|").replace("\r", "").replace("\n", "<br>")
    return s if n is None or len(s) <= n else s[:n] + "…"


lines = [
    "# 答えの質の比べ: 全 91 問の一覧",
    "",
    "Inkling 2 Mini **AD-IQ2_M**（AtomicChat・公式 llama.cpp）と **Fast mixB**（このリポジトリ・inkling-fast）に、同じ問題を同じ条件（文脈 64K・temperature 0・seed 1・考える設定は既定・max_tokens 8,192、needle は 4,096）で 1 回ずつ解かせた結果。問題はすべて自作。条件と流し方は [README.md](README.md)。",
    "",
    "**印**: ○＝正解 / ✕＝答えを出したが不正解 / ⏹＝考える部分が上限で切れて答えが無い（不正解に数える）",
    "",
    "このファイルは `python benchmarks/tools/make_questions_md.py` で作った（問題は `data/quality_suite/`、各モデルの答えの全文は `data/quality/quality_*.json` の `content`）。",
    "",
]

total = {"ad": 0, "mx": 0, "n": 0}


def section(title, kind, problems, answer):
    lines.extend([f"## {title}（{len(problems)} 問）", "", "| ID | 質問 | 正解・採点 | AD-IQ2_M | mixB |", "|---|---|---|:-:|:-:|"])
    a_ok = m_ok = 0
    for p in problems:
        ra, rm = AD.get((kind, p["id"])), MX.get((kind, p["id"]))
        ma, mm = mark(ra), mark(rm)
        a_ok += ma == "○"
        m_ok += mm == "○"
        lines.append(f"| {p['id']} | {cell(p['prompt'], 400)} | {cell(answer(p), 200)} | {ma} | {mm} |")
    lines.extend(["", f"小計: AD-IQ2_M **{a_ok}/{len(problems)}**・mixB **{m_ok}/{len(problems)}**", ""])
    total["ad"] += a_ok
    total["mx"] += m_ok
    total["n"] += len(problems)


code = load("code")
section("コード", "code", code["problems"], lambda p: f"assert {len(p['tests'])} 個を実際に実行して全部通れば正解")
code_h = load("code_hard")
section("難しめのコード", "code_hard", code_h["problems"], lambda p: f"assert {len(p['tests'])} 個を実際に実行して全部通れば正解")
ja = load("ja_short")
section("日本語（読解・知識・算数）", "ja", ja["problems"], lambda p: "・".join(p["accept"]))
mh = load("math_hard")
section("難しめの算数", "math_hard", mh["problems"], lambda p: "・".join(map(str, p["accept"])))
ins = load("instruct")
section("形式の指定（指示に従う力）", "instruct", ins["problems"], lambda p: p["check"] if isinstance(p["check"], str) else json.dumps(p["check"], ensure_ascii=False))
img = load("images")
section("画像", "image", [dict(p, prompt=f"![{p['id']}](data/quality_suite/images/{p['file']})<br>{p['prompt']}") for p in img["problems"]], lambda p: "・".join(map(str, p["all"])))

needle = [
    {"id": f"needle_{int(n[0] * 100):02d}pct", "prompt": f"約 6 万トークンの作り話の記録の {int(n[0] * 100)}% の所に「{n[1]}」を埋め、聞く:「{n[2]}」", "accept": n[3]}
    for n in qe.NEEDLES
]
section("長い文章の中の事実（needle・約 6 万トークン）", "needle", needle, lambda p: "・".join(p["accept"]))

lines.extend([
    "## 合計",
    "",
    f"| | AD-IQ2_M | mixB |",
    f"|---|:-:|:-:|",
    f"| 正解 | **{total['ad']}/{total['n']}** | **{total['mx']}/{total['n']}** |",
    "",
    "- 落とした問はすべて ⏹（考える部分が上限で切れて答えが無い）。答えを出して間違えた問（✕）は両方とも 0",
    "- 2 つは元のモデルが違う（AtomicChat の Uncensored と nokeepai の Unbound）ので、差には量子化と元のモデルの違いが混ざる。PC は 1 台・各問 1 回",
    "",
])
(B / "QUESTIONS.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
print(f"AD {total['ad']}/{total['n']}  mixB {total['mx']}/{total['n']}")
