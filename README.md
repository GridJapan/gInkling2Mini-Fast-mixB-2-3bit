# gInkling2Mini-Fast-mixB-2-3bit

12GB の GPU（Windows・NVIDIA）で、**Inkling 2 Mini** を速く動かすための **mixB 量子化（GPU で動かす専門家の層を 2〜3 ビット）** を、検閲を外した派生モデル **nokeepai/Inkling-2-Mini-Unbound** から自分で作り、**Hugging Face に上げる**までの手順です。

> [!WARNING]
> **このモデルは検閲を外した（uncensored）派生モデルです。** 違法・有害な依頼も断らないことを確かめています。使う人と使い道は、使う側の責任で管理してください。公開・共有するときは、モデルカードにこのことを必ず書いてください。

## 何ができるか（Windows 11・RTX 4070 SUPER 12GB・2026-11-28 に確かめた値）

| 項目 | 値 |
|---|---|
| できあがりの大きさ | 10,520 MiB（約 10.3 GiB）・全体の平均 3.39 ビット |
| 動かすエンジン | [hridaya423/llama.cpp の `inkling-fast` ブランチ](https://github.com/hridaya423/llama.cpp/tree/inkling-fast)（**公式の llama.cpp では動かない**） |
| 文脈 64K のとき | VRAM 約 11.5GB・生成 約 58 tok/s・入力の読み 約 1,500〜1,750 tok/s |
| 文脈 256K のとき | KV q4_0・`-ub 512`・専門家の一部を CPU で、VRAM 約 11.8GB・生成 約 45 tok/s・入力の読み 約 1,400 tok/s |
| 画像の入力 | 別ファイルの mmproj（`mmproj-Inkling-2-Mini-BF16.gguf`）で可 |

数値は 1 台・1 回ずつの測定です。

## 「Fast」「mixB」「2-3bit」の意味

- **Fast**: `inkling-fast` ブランチ（CUDA のカーネルの融合・`--pad-exps` など）で動かす版、という意味
- **mixB**: `inkling-fast` の作者が [docs/inkling2-fast.md](https://github.com/hridaya423/llama.cpp/blob/inkling-fast/docs/inkling2-fast.md) で付けた、量子化の配合の名前。層ごとに型を混ぜる
- **2-3bit**: GPU で動かす専門家の層を 2〜3 ビットにする（下の表）。注意の層などは Q6_K なので、全体の平均は 3.39 ビット

| 部分 | 型 |
|---|---|
| 専門家（下の 2 つ以外） | IQ2_S（約 2.5 ビット） |
| 専門家（ループする層 6〜17）と、層 18〜21 の down | IQ3_XXS（約 3.1 ビット） |
| 専門家（層 22〜23） | IQ4_NL（約 4.5 ビット） |
| 残り（注意の層など） | Q6_K |
| 埋め込み | Q8_0 |

## 元にしたもの（ライセンス）

| もの | 場所 | ライセンス |
|---|---|---|
| 元のモデル | [thinkingmachines/Inkling-2-Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini) | モデルのページを確かめる |
| 検閲を外した派生 | [nokeepai/Inkling-2-Mini-Unbound](https://huggingface.co/nokeepai/Inkling-2-Mini-Unbound) | Apache-2.0 |
| その BF16 の GGUF | [bartowski/nokeepai_Inkling-2-Mini-Unbound-GGUF](https://huggingface.co/bartowski/nokeepai_Inkling-2-Mini-Unbound-GGUF) | Apache-2.0 |
| imatrix・mmproj | [ggml-org/Inkling-2-Mini-GGUF](https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF) | モデルのページを確かめる |
| エンジンと配合 | [hridaya423/llama.cpp `inkling-fast`](https://github.com/hridaya423/llama.cpp/tree/inkling-fast) | MIT（llama.cpp と同じ） |

- imatrix は元のモデル（ggml-org）のものを、検閲を外した派生に使っている（Unbound 自身で作った imatrix ではない）
- 作者が元のモデル（検閲あり）で作った mixB は、すでに [hridya423/Inkling-2-Mini-12GB-GGUF](https://huggingface.co/hridya423/Inkling-2-Mini-12GB-GGUF) にある。作者の示す品質（KLD 0.048・top-1 一致 90.9%）は、その元のモデルでの値で、このリポジトリの Unbound 版の値ではない

## 手順

### 0. 要るもの

- Windows 11・NVIDIA の GPU（12GB・この手順は sm_89 = RTX 40 系）・新しめのドライバ
- Visual Studio Build Tools 2022（C++ のツール。CMake と Ninja が付いてくる）
- Python 3.10 以降・git・curl
- ディスクの空き 70GB 以上（BF16 が約 49 GiB。C が足りなければ別のドライブで行う）

### 1. 重みを落とす

```powershell
# 作業の場所（例。空きのあるドライブにする）
$W = "D:\models\inkling-mixB"; mkdir "$W\src" -Force
curl.exe -fL -C - -o "$W\src\nokeepai_Inkling-2-Mini-Unbound-bf16.gguf" https://huggingface.co/bartowski/nokeepai_Inkling-2-Mini-Unbound-GGUF/resolve/main/nokeepai_Inkling-2-Mini-Unbound-bf16.gguf
curl.exe -fL -o "$W\src\imatrix.gguf" https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF/resolve/main/imatrix.gguf
curl.exe -fL -o "$W\src\mmproj-Inkling-2-Mini-BF16.gguf" https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF/resolve/main/mmproj-Inkling-2-Mini-BF16.gguf
```

確かめ方: 大きさが Hugging Face のページの値と同じで、ファイルの頭が `GGUF`（BF16 は 52,226,509,952 バイト）。

### 2. inkling-fast をソースからビルドする

ビルド済みのファイルもフォークのリリースにあるが、この手順ではソースを読んでからビルドした（個人のフォークのため）。

```powershell
git clone -b inkling-fast https://github.com/hridaya423/llama.cpp D:\build\llama.cpp-inkling-fast
```

CUDA Toolkit は、インストールせずに NVIDIA 公式の部品ごとの ZIP（https://developer.download.nvidia.com/compute/cuda/redist/ ・`redistrib_12.9.1.json`）から、次の 5 つを 1 つのフォルダ（例 `D:\build\cuda\12.9`）に展開しても使える。SHA256 は JSON の値で確かめる。

- cuda_nvcc・cuda_cudart・libcublas・cuda_cccl・**cuda_nvml_dev**（これが無いと `nvml.h` が無くてビルドが止まる）

ビルドは [scripts/build-inkling-fast.bat](scripts/build-inkling-fast.bat)（場所を自分の PC に合わせて直す）。約 5 分。

確かめ方: `build\bin\llama-quantize.exe --help` に `--pad-exps` が出る。

### 3. mixB に量子化する

[scripts/quantize-mixB.bat](scripts/quantize-mixB.bat)（場所を直す）。i7-14700F・20 スレッドで約 33.5 分。

```text
llama-quantize --pad-exps --imatrix imatrix.gguf
  --token-embedding-type q8_0 --output-tensor-type q6_k
  --tensor-type "blk\.(22|23)\.ffn_.*_exps=iq4_nl"
  --tensor-type "blk\.(6|7|8|9|10|11|12|13|14|15|16|17)\.ffn_.*_exps=iq3_xxs"
  --tensor-type "blk\.(18|19|20|21)\.ffn_down_exps=iq3_xxs"
  --tensor-type "ffn_.*_exps=iq2_s"
  nokeepai_Inkling-2-Mini-Unbound-bf16.gguf Inkling-2-Mini-Unbound-mixB.gguf Q6_K 20
```

- `--tensor-type` は、細かい指定から先に書く（この順のまま）
- `--pad-exps` が無いと、down の行の幅（1152）が 256 で割り切れず、IQ2・IQ3 が使えずに IQ4_NL になる

確かめ方: 最後に `quant size = 10520.46 MiB (3.39 BPW)` 前後が出る。

### 4. 動かして確かめる

```powershell
# inkling-fast の bin と CUDA の bin を PATH に足してから
llama-server -m Inkling-2-Mini-Unbound-mixB.gguf --mmproj mmproj-Inkling-2-Mini-BF16.gguf --no-mmproj-offload `
  -ngl 99 -fa on --jinja -c 65536 -b 512 -ub 512 -ctk q8_0 -ctv q8_0 -t 8 -np 1 `
  -ot "blk\.(22|23)\.ffn_.*_exps=CPU" --host 127.0.0.1 --port 8080
```

[scripts/run_mixb_test.py](scripts/run_mixb_test.py) は、起動 → 短い質問・画像・200 字の説明で応答と速さを見る → 止める、を行う。

- 読み込みが遅いとき（USB のドライブなど）は、モデルを内蔵の NVMe に置く。`--load-mode none` で RAM の使用も減る

### 5. Hugging Face に上げる

1. **アカウント**: https://huggingface.co/join で作る（メールの確認まで）
2. **アクセストークン**: Settings → Access Tokens → New token。種類は **Write**（または上げ先のリポジトリだけに書ける fine-grained）。**トークンは誰にも見せない・Git に入れない・チャットに貼らない**
3. **CLI を入れてログイン**（トークンは、このコマンドが聞いてきたときに自分で貼る）
   ```powershell
   pip install -U "huggingface_hub[cli]"
   hf auth login
   hf auth whoami
   ```
4. **モデルのリポジトリを作る**（`<ユーザー名>` は自分の Hugging Face の名前）
   ```powershell
   hf repo create <ユーザー名>/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF --repo-type model
   ```
5. **モデルカードを用意する**: [MODEL_CARD_TEMPLATE.md](MODEL_CARD_TEMPLATE.md) を `README.md` という名前で写し、`<…>` を埋める。**検閲を外したモデルであること・inkling-fast が要ること・元のモデルとライセンス**を必ず書く
6. **上げる**（10GB を超えるファイルも、そのまま上げられる）
   ```powershell
   hf upload <ユーザー名>/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF .\README.md README.md
   hf upload <ユーザー名>/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF D:\models\inkling-mixB\Inkling-2-Mini-Unbound-mixB.gguf Inkling-2-Mini-Unbound-mixB.gguf
   hf upload <ユーザー名>/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF D:\models\inkling-mixB\src\mmproj-Inkling-2-Mini-BF16.gguf mmproj-Inkling-2-Mini-BF16.gguf
   ```
7. **確かめる**: モデルのページでファイルの大きさが手元と同じか、`hf download` で落とし直して起動できるか

## このリポジトリのファイル

| ファイル | 中身 |
|---|---|
| [scripts/build-inkling-fast.bat](scripts/build-inkling-fast.bat) | inkling-fast を CUDA 12.9・sm_89・Ninja でビルドする |
| [scripts/quantize-mixB.bat](scripts/quantize-mixB.bat) | BF16 から mixB を作る |
| [scripts/run_mixb_test.py](scripts/run_mixb_test.py) | 起動して応答・画像・速さを確かめて止める |
| [MODEL_CARD_TEMPLATE.md](MODEL_CARD_TEMPLATE.md) | Hugging Face のモデルカードのひな形 |

scripts の中の場所（`U:\…`）は、作者の PC のもの。自分の PC の場所に直して使う。

## 謝辞

量子化の配合（mixB）と高速化のエンジンは [hridaya423](https://github.com/hridaya423) の `inkling-fast` によるもの。検閲を外した派生は [nokeepai](https://huggingface.co/nokeepai)、GGUF は [bartowski](https://huggingface.co/bartowski) と [ggml-org](https://huggingface.co/ggml-org) によるもの。
