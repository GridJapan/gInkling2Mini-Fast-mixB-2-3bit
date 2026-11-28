# benchmarks — Inkling 2 Mini AD-IQ2_M と Fast mixB の比べ（生データ・問題・道具）

同じ PC で、**Inkling 2 Mini AD-IQ2_M**（AtomicChat の GGUF・公式 llama.cpp）と、このリポジトリの **Fast mixB**（inkling-fast）を、速さと答えの質で比べたときの生データです。結果の表と結論は、リポジトリ直下の [README の「AD-IQ2_M との比べ」](../README.md#ad-iq2_m-との比べ) にあります。

> [!IMPORTANT]
> **2 つは元のモデルが違います。** AD-IQ2_M は AtomicChat の「Inkling 2 Mini Uncensored」、mixB は nokeepai の「Inkling 2 Mini Unbound」で、どちらも Inkling 2 Mini の検閲を外す方向に手を入れた別のモデルです。ここでの差は「量子化の違い」と「元のモデルの違い」が混ざったもので、分けられません。PC は 1 台、質の問題は各問 1 回、問題は自作です。

## 中身

```text
benchmarks\
├─ README.md                 … これ
├─ data\
│  ├─ speed\                 … 速さの比べ（2026-11-28 10:03〜10:57）
│  │  ├─ bench_…_64k_ad_….json            AD-IQ2_M・文脈 64K（各 3 回・needle 1 回）
│  │  ├─ bench_…_64k_mixb_….json          mixB・文脈 64K
│  │  ├─ bench_…_256k_ad_….json           AD-IQ2_M・文脈 256K
│  │  ├─ bench_…_256k_mixb_….json         mixB・文脈 256K（-ub 512。管理ウィンドウの既定）
│  │  ├─ bench_…_256k_mixb_ub32_….json    mixB・文脈 256K を AD と同じ考え方（-ub 32・--no-op-offload）で測った参考
│  │  └─ bench_…_256k_mixb_needle100k_….json  mixB・256K・約 10 万トークンの needle（1 回）
│  ├─ quality\               … 答えの質の比べ（2026-11-28 11:19〜13:00）
│  │  ├─ quality_ad.json・quality_mixb.json            code・ja・instruct・image・needle の 71 問
│  │  ├─ quality_hard_ad.json・quality_hard_mixb.json  code_hard・math_hard の 20 問
│  │  ├─ loop_opencode_t1_ad.json・…_mixb.json         長い創作でのループ（3 回ずつ）
│  │  └─ perplexity_ad_mixb.json                       perplexity（日本語・英語）
│  ├─ quality_suite\         … 質の問題（自作。JSON 6 つと画像 6 枚。全 91 問の一覧は QUESTIONS.md）
│  └─ ad_only\               … 参考: AD-IQ2_M だけの記録（2026-11-27 の 32K・5 回、2026-11-28 の 256K の形の比べ）
└─ tools\
   ├─ openai_compat_bench.py … 速さを測る（OpenAI 互換 API に投げる）
   ├─ quality_eval.py        … 質の問題を流して機械的に採点する
   ├─ loop_test.py           … 長い創作でループするかを数える
   ├─ request_capture_proxy.py … クライアント（OpenCode）が送る依頼を保存する（loop_test の --template を作る）
   ├─ ppl_prepare.py         … perplexity の本文を取ってくる（本文はリポジトリに入れない）
   └─ make_quality_images.py … 画像の問題の PNG を作る（PNG は入れてあるので、ふつうは流さない）
```

道具はすべて Python 3.10 以降の標準ライブラリだけで動きます（`make_quality_images.py` だけ Pillow が要る）。**OpenAI 互換の API に投げるだけなので、Mac（llama-server の Metal 版など）でも同じコマンドで流せます。**

## 測った条件

| | AD-IQ2_M | Fast mixB |
|---|---|---|
| モデル | AtomicChat `Inkling-2-Mini-Uncensored-AD-IQ2_M.gguf`（8,665,091,680 B）＋ `mmproj-Inkling-2-Mini-Uncensored-F16.gguf`（639,348,448 B） | `Inkling-2-Mini-Unbound-mixB.gguf`（11,043,480,544 B。元は nokeepai の Unbound BF16）＋ `mmproj-Inkling-2-Mini-BF16.gguf`（641,805,984 B）。[Hugging Face](https://huggingface.co/gj-tobisako/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF) のものと同じファイル |
| エンジン | 公式 llama.cpp b12680（`llama-b12680-bin-win-cuda-12.4-x64.zip`） | inkling-fast（hridaya423/llama.cpp・commit 273fae833・build 12622）を CUDA 12.9.1・sm_89 で自分でビルドしたもの。**setup.ps1 が落とすビルド済みのエンジン（リリース `inkling-fast-4d46c81b8`・CUDA 12.4）とは別のビルド** |
| 文脈 64K | `-c 65536 -ctk q4_0 -ctv q4_0 -b 2048 -ub 32 -lm none`・mmproj は CPU・専門家 24 層とも GPU | `-c 65536 -ctk q8_0 -ctv q8_0 -b 512 -ub 512 -t 8 -lm none`・mmproj は CPU・専門家 22 層 GPU（22・23 層が CPU） |
| 文脈 256K | `-c 262144 -ctk q4_0 -ctv q4_0 -b 2048 -ub 32 -lm none --no-op-offload`・専門家 21 層 GPU | `-c 262144 -ctk q4_0 -ctv q4_0 -b 512 -ub 512 -t 8 -lm none`・専門家 16 層 GPU（0〜5・22・23 層が CPU） |

- PC: Windows 11 Home（26200）・Intel Core i7-14700F・RAM 32GB・NVIDIA GeForce RTX 4070 SUPER 12GB（12,282MiB）・ドライバ 610.88。重みはどちらも NVMe の SSD
- llama.cpp の引数は、それぞれのエンジンで 12GB に入るいちばん速い形にした。公式 llama.cpp は Inkling 2 の相対位置バイアスの計算用の領域が「文脈 × -ub」に比例して大きくなる（64K・-ub 512 で 6GB を超える）ので、AD は -ub 32 にしかできない。inkling-fast はこの領域が小さく（64K・-ub 512 で 568MiB）、-ub 512 にできる。入力処理の速さの差の多くはここから来る
- どちらも管理ウィンドウ（AD は同じ形の別の管理ウィンドウ）の OpenAI 互換の口に投げた。考える設定はモデルの既定のまま（`reasoning_effort` などは送らない）

### 速さ（`openai_compat_bench.py`）

- temperature 0・seed 1・`cache_prompt: false`（同じ入力の繰り返しで速く見えないように）・各 3 回（needle は 1 回）
- 生成の長さは `ignore_eos` でそろえる（short 512・long 128・image 256 トークン）
- 「最初のトークンまで」は、ストリームで最初の中身（考えか本文）が届くまで。入力処理の時間を含む
- VRAM は GPU 全体（nvidia-smi。ほかのアプリの分 約 0.4〜0.7GB を含む）、RAM は llama-server のワーキングセット（`--server-port` を付けたとき）
- 読み込みの秒（`loadSeconds`）は、測る前に管理ウィンドウの「モデル再起動」を 3 回して、ログの応答までの秒を読んで JSON に書き足した。重みが Windows のファイルキャッシュに残っていた見込みが高い（PC を起動し直した直後の値ではない）
- needle は、約 6 万（または 10 万）トークンの繰り返しの 1 割・5 割・9 割の所に事実を 3 つ埋め、3 つとも答えさせる（`needleFound`）

### 質（`quality_eval.py`・`loop_test.py`・perplexity）

- 文脈 64K（起動の形は上の表の 64K の行）。temperature 0・seed 1・max_tokens 8,192（needle は 4,096）・1 問 1 回
- 問題は自作（[data/quality_suite/](data/quality_suite/)）。採点は機械的: コードは最後の ```python ブロックの assert を `python -I` で実行（10 秒まで）、日本語と算数は最後の「答え: 」の後ろを比べる、形式は決まりで確かめる、画像と needle は語が入っているか
- `quality_suite` の問題の数: code 20・code_hard 10・ja 30（読解・知識・算数 10 ずつ）・math_hard 10・instruct 10・image 6、ほかに needle 5（約 60,200 トークンの作り話の港町の日誌の 5%・25%・50%・75%・95% の所に事実を 1 つずつ埋めて問う。本文は `quality_eval.py` が作る）で、合計 91 問
- 日本語の r08 は問題があいまい（いつもの電車にも 1 本前の電車にも読める）だったので、5 と 20 の両方を正解にした（両方のモデルとも上限で切れて答えを出さなかったので、点数は変わらない）
- ループ: OpenCode が送る依頼（system・tools 11,020 トークン）の user の文だけを「灯台守とカモメの物語を 6,000 字で」に差し替え、temperature 1.0・repeat_penalty 1.0・seed 1〜3・max_tokens 16,384。10 字以上の同じ文が 4 回以上、または終わりの同じかたまりが 300 字以上ならループ
- perplexity: `llama-perplexity -c 512 -b 512 -ub 512 -ngl 99 -fa on -t 8`（KV は f16）。日本語は青空文庫の芥川龍之介「羅生門」「蜘蛛の糸」（13 塊）、英語は Project Gutenberg #1661「The Adventures of Sherlock Holmes」の本文の先頭 6 万字（31 塊）。mixB は `-ot "blk\.(22|23)\.ffn_.*_exps=CPU"` を足した。トークナイザは同じ（塊の数が同じ）なので値は比べられる。広く知られた作品なので、モデルが覚えている分だけ低めに出る。値の大きさより 2 つの差を見る
- KLD・top-1 一致（BF16 を基準）は測っていない（BF16 は 52GB で、この PC の RAM にも VRAM にも入らない。AD は元のモデルが違うので、Unbound の BF16 を基準にしてもともと意味が薄い）

## 同じ測定の流し方

Windows の PowerShell で、このリポジトリのフォルダから流します。mixB は管理ウィンドウ（[かんたんインストール](../README.md#かんたんインストール)）の API の口 `http://127.0.0.1:8232/v1` に投げます。`use-manager.py run` で包むと、管理サーバーを起動してモデルを読み込み、終わったら止めます（管理ウィンドウを開いていれば、それをそのまま使います）。

```powershell
# 速さ（文脈 64K で測るなら、先に workspace\_internal\model-settings\inkling2_mixb.json に {"contextSize": 65536} を書く）
python app\ManagementServer\use-manager.py run --model inkling2_mixb --load -- `
  python benchmarks\tools\openai_compat_bench.py --base http://127.0.0.1:8232/v1 --model inkling2_mixb `
  --runs 3 --only short,long,long30k,long60k,image,needle60k:1 --server-port 8233 --out bench_64k_mixb.json

# 256K のとき（既定）は、6 万の代わりに 10 万の needle も
#   --only short,long,long30k,image,needle100k:1

# 答えの質（91 問。64K で流した）
python app\ManagementServer\use-manager.py run --model inkling2_mixb --load -- `
  python benchmarks\tools\quality_eval.py --base http://127.0.0.1:8232/v1 --model inkling2_mixb `
  --only code,ja,instruct,image,needle --out quality_mixb.json
python app\ManagementServer\use-manager.py run --model inkling2_mixb --load -- `
  python benchmarks\tools\quality_eval.py --base http://127.0.0.1:8232/v1 --model inkling2_mixb `
  --only code_hard,math_hard --out quality_hard_mixb.json

# ループ（OpenCode の依頼を使う場合は、先に request_capture_proxy.py で OpenCode が送る依頼を保存し、--template に渡す）
python benchmarks\tools\loop_test.py --base http://127.0.0.1:8232/v1 --model inkling2_mixb `
  --variants "opencode_t1:temperature=1.0,repeat_penalty=1.0" --seeds 1,2,3 --max-tokens 16384 `
  --template captured\0001.json --out loop_mixb.json

# perplexity（本文を取ってきて、inkling-fast の llama-perplexity で測る。今回は inkling-fast を自分でビルドするときに llama-perplexity も作った）
python benchmarks\tools\ppl_prepare.py --out ppl_text
llama-perplexity -m <mixB の gguf> -f ppl_text\ja.txt -c 512 -b 512 -ub 512 -ngl 99 -fa on -t 8 -ot "blk\.(22|23)\.ffn_.*_exps=CPU"
llama-perplexity -m <mixB の gguf> -f ppl_text\en.txt -c 512 -b 512 -ub 512 -ngl 99 -fa on -t 8 -ot "blk\.(22|23)\.ffn_.*_exps=CPU"
```

- AD-IQ2_M（ほかのモデル）と比べるときは、そのモデルを llama-server で起動して `--base`（と `--model`）をその口にする。`--server-port` は Windows で llama-server のワーキングセットを測るときだけ要る
- **Mac**: 同じ Python のコマンドで流せる（`python3`。パスの `\` は `/`）。`--server-port` の RAM の記録は Windows だけ、VRAM の記録は nvidia-smi がある PC だけで、無ければ飛ばす。mixB は inkling-fast のエンジンが要る（公式 llama.cpp では動かない）
- `loop_test.py` を `--template` なしで流すと、OpenCode の system・tools が無い短い依頼になる（今回の結果とは条件が違う）。OpenCode の依頼の保存は `python benchmarks\tools\request_capture_proxy.py --listen 8239 --upstream http://127.0.0.1:8232 --dir captured` を立て、OpenCode の baseURL を `http://127.0.0.1:8239/v1` にして 1 回頼む。保存した依頼には、その PC のフォルダの名前などが入るので、公開しない
- perplexity の本文は、取得の道具 `ppl_prepare.py` と次の出典だけを置き、本文そのものは入れていない
  - 青空文庫 芥川龍之介「羅生門」 https://www.aozora.gr.jp/cards/000879/files/127_ruby_150.zip
  - 青空文庫 芥川龍之介「蜘蛛の糸」 https://www.aozora.gr.jp/cards/000879/files/92_ruby_164.zip
  - Project Gutenberg #1661 A. C. Doyle "The Adventures of Sherlock Holmes" https://www.gutenberg.org/files/1661/1661-0.txt

## 公開する前に置き換えたもの

生データの値（数値・答えの本文）は変えていません。公開のために、次の文字だけを置き換えました。

| 元 | 置き換えたあと | どこ |
|---|---|---|
| モデルを置いたフォルダ（測った PC の場所） | `%MODELS%\` | `data\ad_only\bench_2026-11-28_…_256K_….json` の `cmd`（14 か所）、`data\quality\perplexity_ad_mixb.json` の `cmd`（4 か所） |
| perplexity の本文を置いたフォルダ | `%PPL_TEXT%\` | `data\quality\perplexity_ad_mixb.json` の `cmd`（4 か所） |
| OpenCode の作業フォルダ（ユーザーのフォルダの下の一時フォルダ） | `%USERPROFILE%\AppData\Local\Temp\<作業フォルダ>\capproj` | `data\quality\loop_opencode_t1_mixb.json` の 3 回目の考えた部分（モデルが system に書かれた作業フォルダを書き写した 1 か所） |
| 道具の説明の、作者の別のリポジトリでの使い方 | このリポジトリの README を指す 1 行 | `tools\openai_compat_bench.py`・`tools\quality_eval.py` の冒頭の説明 |
| 道具の説明の、生データの場所 | このフォルダの中の場所（`tools/…`・`data/quality_suite/images`） | `data\ad_only\bench_2026-11-28_…_256K_….json` の `note`、`tools\make_quality_images.py` の説明 |

- ほかに、ユーザー名・ホスト名・メール・トークン・API キー・社内の URL が無いことを確かめた（JSON の `host` は OS の版 `Windows-11-10.0.26200-SP0` だけ、`base` は `127.0.0.1`）
- 質の問題とループの依頼は、自作の無害なもの（コード・算数・知識・形式・図形の画像・作り話の日誌・灯台守の物語）だけで、有害な依頼やそれへの答えは入っていない
- OpenCode の依頼そのもの（`--template` に渡した JSON）は、その PC のフォルダの名前などが入るので入れていない
