# gInkling2Mini-Fast-mixB-2-3bit

**紹介のページ（GitHub Pages）**: https://gridjapan.github.io/gInkling2Mini-Fast-mixB-2-3bit/

> **English summary**: Run **Inkling 2 Mini Unbound** (an uncensored derivative) on a **12 GB NVIDIA GPU on Windows** at about 45 tok/s with a 256K context, using the **mixB** quantization (MoE experts at 2–3 bit) and the [`inkling-fast`](https://github.com/hridaya423/llama.cpp/tree/inkling-fast) build of llama.cpp. `setup.ps1` downloads the model from [Hugging Face](https://huggingface.co/gj-tobisako/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF) and the prebuilt engine (RTX 40 series), and installs a small manager window that starts the model on demand and exposes an OpenAI-compatible API on `http://127.0.0.1:8232/v1`. The rest of this README is in Japanese.

12GB の GPU（Windows・NVIDIA）で、**Inkling 2 Mini**（画像も読める MoE のモデル）を、文脈 256K のまま速く動かすためのリポジトリです。

- **モデル**: 検閲を外した派生 **nokeepai/Inkling-2-Mini-Unbound** を、**mixB**（GPU で動かす専門家の層を 2〜3 ビット）に量子化したもの。[Hugging Face で公開](https://huggingface.co/gj-tobisako/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF)しています
- **管理ウィンドウ**（`app\`）: モデルを使うときだけ起動し、使わなければ降ろす小さなアプリ。OpenAI 互換の API（`http://127.0.0.1:8232/v1`）を出すので、OpenCode などからそのまま使えます
- **かんたんインストール**: `setup.ps1` を 1 回実行すると、モデル・エンジン・管理ウィンドウがそろいます

> [!WARNING]
> **このモデルは検閲を外した（uncensored）派生モデルです。** 違法・有害な依頼も断らないことを確かめています。使う人と使い道は、使う側の責任で管理してください。公開・共有するときは、このことを必ず伝えてください。

![管理ウィンドウ](docs/images/manager-window.png)

## 目次

- [安全について（マルウェア等）](#安全についてマルウェア等)
- [できること](#できること)
- [AD-IQ2_M との比べ](#ad-iq2_m-との比べ)（[速さ](#速さの比べ)・[答えの質](#答えの質の比べ)・[どちらが何に向くか](#どちらが何に向くか)・[注意](#比べの注意)）
- [必要なもの](#必要なもの)
- [かんたんインストール](#かんたんインストール)
- [管理ウィンドウの使い方](#管理ウィンドウの使い方)
- [OpenAI 互換 API の使い方](#openai-互換-api-の使い方)
- [よくあるつまずき](#よくあるつまずき)
- [アンインストール](#アンインストール)
- [このリポジトリの中身](#このリポジトリの中身)
- [「Fast」「mixB」「2-3bit」の意味](#fastmixb2-3bitの意味)
- [元にしたもの・ライセンス](#元にしたものライセンス)
- [自分で量子化する場合](#自分で量子化する場合)
- [Hugging Face に上げる場合](#hugging-face-に上げる場合)
- [謝辞](#謝辞)

## 安全について（マルウェア等）

2026-11-27、「無検閲の Inkling 2 Mini」を名乗るマルウェア入りの GGUF（例 `Mir2k/Inkling-2-Mini-Uncensored-GGUF`。Hugging Face が無効化済み）が報告されました（[Malspark の記事](https://malspark.com/blog/malicious-gguf-models-hugging-face/)）。手口は、GGUF の**末尾（モデルの重みが終わった後ろ）に Windows の RAT を隠し**、**チャットのテンプレート**を書き換えて、モデルに PowerShell のコマンドを出させるものです。**このリポジトリ・この Hugging Face のモデルは、それとは関係ありません。**

| ファイル | 大きさ（バイト） | SHA256 |
|---|---|---|
| `Inkling-2-Mini-Unbound-mixB.gguf` | 11,043,480,544 | `7fe0a9f1a5d2a8ec2dee3ac8fdbfadd2dcccadb7e45901620d4a1eec99916ea8` |
| `mmproj-Inkling-2-Mini-BF16.gguf` | 641,805,984 | `e914997fe07fb2066bfdce855ec7275c15bc2b624e5423149f1027839593d9cb` |

- `setup.ps1` は、落としたあとに大きさと SHA256 を Hugging Face の値と照らして確かめます。手で落としたときは `Get-FileHash <ファイル> -Algorithm SHA256` で上の表と照らしてください
- 上げる前に確かめたこと: 最後のテンソルの終わり＝ファイルの大きさ（**末尾の余り 0 バイト**）、テンソルの後ろに実行ファイルの印（`MZ`）が無い、チャットのテンプレートに `powershell`・`pwsh`・`iex`・`cmd.exe`・`Start-Process`・ダウンロードの命令が無い。元にした `bartowski/nokeepai_Inkling-2-Mini-Unbound-GGUF`（BF16）と `ggml-org/Inkling-2-Mini-GGUF`（imatrix・mmproj）も同じ方法で確かめた
- **ここ以外（名前の似た別のアカウント・Ollama などへの写し）から落とさないでください**
- **頼んだ作業と関係のないコマンドを、モデルが出してきたら実行しないでください。** とくに、返事の頭に毎回 PowerShell が付く、モデルのファイル（.gguf）を読み出す、Base64 を戻す、ダウンロードして実行する、といったコマンドは、偽物のモデルが使う手口です。コーディングエージェント（OpenCode など）で使うときは、知らないコマンドは確認してから実行する設定にしておくと安心です。

## できること

Windows 11・RTX 4070 SUPER 12GB・RAM 32GB で、2026-11-28 に確かめた値です（1 台・1 回ずつの測定）。

| 文脈の長さ | 置き方（自動） | 生成 | 入力の読み | VRAM |
|---|---|---|---|---|
| **256K（262,144・既定）** | KV q4_0・`-ub 512`・専門家の 8〜10 層を CPU | 約 43〜45 tok/s | 約 1,400 tok/s | 約 11.2〜11.8GB |
| 64K（65,536） | KV q8_0・`-ub 512`・専門家の 2 層を CPU | 約 58 tok/s | 約 1,500〜1,750 tok/s | 約 11.5GB |

- 画像の入力ができます（画像用の mmproj は CPU に置き、VRAM を専門家に回します）
- 考えてから答えるモデルです（応答の `reasoning_content` に考えた中身が入ります）。`max_tokens` は多め（1,000 以上）にしてください
- 同じ PC の Inkling 2 Mini AD-IQ2_M（公式の llama.cpp）と比べ、**約 10 万トークンの長い入力**を読む速さが ***6.4 倍***（178 → 1,138 tok/s）になり、答え始めるまでが ***557 秒 → 87 秒*** に縮みました。 64K でも入力の読みが 3.6〜5.7 倍、生成はほぼ同じでした（[AD-IQ2_M との比べ](#ad-iq2_m-との比べ)）
- GPU の空きは、ほかのアプリ（ブラウザなど）で 0.3〜0.8GB 動きます。管理ウィンドウは起動のたびに空きを測り、入るだけの専門家を GPU に置きます（入らない分は CPU。遅くはなりますが、あふれて止まることはありません）

## AD-IQ2_M との比べ

同じ PC（Windows 11・RTX 4070 SUPER 12GB・i7-14700F・RAM 32GB・ドライバ 610.88）で、2026-11-28 に、**Inkling 2 Mini AD-IQ2_M**（AtomicChat の GGUF 8.1GiB・公式 llama.cpp b12680）と、このリポジトリの **Fast mixB**（10.3GiB・inkling-fast）を比べました。生データ・問題・道具と、条件・流し方は [benchmarks/](benchmarks/README.md) にあります。

| | AD-IQ2_M | Fast mixB |
|---|---|---|
| 元のモデル | AtomicChat の Inkling 2 Mini **Uncensored** | nokeepai の Inkling 2 Mini **Unbound** |
| エンジン | 公式 llama.cpp b12680（CUDA 12.4） | inkling-fast（commit 273fae833・CUDA 12.9.1・sm_89 で自分でビルド） |
| 64K の形 | KV q4_0・`-ub 32`・専門家は全部 GPU | KV q8_0・`-ub 512`・専門家 2 層を CPU |
| 256K の形 | KV q4_0・`-ub 32`・`--no-op-offload`・専門家 3 層を CPU | KV q4_0・`-ub 512`・専門家 8 層を CPU |

公式 llama.cpp は、Inkling 2 の相対位置バイアスの計算用の領域が「文脈 × `-ub`」に比例して大きくなるので、12GB では AD を `-ub 32` にしかできません。inkling-fast はこの領域が小さく `-ub 512` にできるので、入力処理の速さの差の多くはここから来ます。

### 速さの比べ

temperature 0・seed 1・`cache_prompt: false`・各 3 回の平均（needle は 1 回）。矢印の左が AD-IQ2_M、右が Fast mixB です。

**文脈 64K（65,536）**

| 入力 | 入力トークン | 入力処理 tok/s | 生成 tok/s | 最初のトークンまで 秒 |
|---|---:|---|---|---|
| 短い入力（生成 512） | 45 | 155 → 192 | 55.8 → 58.6 | 0.38 → 0.33 |
| 約 3.4K（生成 128） | 3,447 | **486 → 1,754（3.6 倍）** | 52.7 → 54.1 | 7.21 → 2.06 |
| 約 3 万 | 29,627 | **361 → 1,720（4.8 倍）** | 46.2 → 45.7 | 82.1 → 17.4 |
| 約 6 万 | 59,292 | **271 → 1,531（5.7 倍）** | 41.5 → 40.1 | 219.1 → 39.0 |
| 画像 1 枚（256×256・生成 256） | 92 | 130 → 111 | 57.1 → 59.3 | 0.83 → 0.99 |
| needle 約 6 万（事実 3 つ） | 59,368 | 271 → 1,532 | 42.8 → 40.4 | 219.2 → 39.0 |

**文脈 256K（262,144・管理ウィンドウの既定）**

| 入力 | 入力トークン | 入力処理 tok/s | 生成 tok/s | 最初のトークンまで 秒 |
|---|---:|---|---|---|
| 短い入力 | 45 | 96 → 103 | 49.0 → 45.1 | 0.61 → 0.53 |
| 約 3.4K | 3,447 | **316 → 1,392（4.4 倍）** | 46.7 → 42.4 | 11.06 → 2.60 |
| 約 3 万 | 29,627 | **260 → 1,413（5.4 倍）** | 40.4 → 37.6 | 114.2 → 21.1 |
| 画像 1 枚 | 92 | 89 → 90 | 49.0 → 45.1 | 1.16 → 1.14 |
| needle 約 10 万（事実 3 つ） | 98,893 | **178 → 1,138（6.4 倍）** | 35.7 → 29.6 | 556.6 → 87.2 |

- 256K の needle 10 万の AD の値は、前日（2026-11-27 23:59）に同じ形で測ったもの（[benchmarks/data/ad_only/](benchmarks/data/ad_only/) の `D_n21_long`）。ほかは 2026-11-28 に続けて測った

**メモリ・読み込み**

| 項目 | AD-IQ2_M 64K | mixB 64K | AD-IQ2_M 256K | mixB 256K |
|---|---|---|---|---|
| VRAM（GPU 全体）読み込み後 → 最大 | 9,757 → 9,878MiB | 11,421 → 11,458MiB | 11,634 → 11,851MiB | 11,706 → 11,772MiB |
| llama-server の RAM 読み込み後 → 最大 | 1,691 → 2,656MiB | 2,964 → 4,645MiB | 2,793 → 3,418MiB | 5,104 → 5,730MiB |
| 読み込み（モデル再起動 3 回） | 8.0・3.5・3.6 秒 | 4.5・4.0・4.0 秒 | 3.5・3.6・3.6 秒 | 6.0・5.6・5.9 秒 |
| needle | 6 万 3/3 | 6 万 3/3 | 10 万 3/3 | 10 万 3/3 |

- VRAM はほかのアプリの分（約 0.4〜0.7GB）を含む。mixB の RAM には CPU に置いた専門家の分を含む
- 読み込みの秒は、重みが Windows のファイルキャッシュに残っていた見込みが高い（PC を起動し直した直後の値は測っていない）
- mixB の 256K を AD と同じ考え方（`-ub 32`・`--no-op-offload`）で測ると、入力処理は 147〜148 tok/s と AD より遅かった（[benchmarks の `256k_mixb_ub32`](benchmarks/data/speed/)）。`-ub 512` にして 1,392〜1,413 tok/s になったので、管理ウィンドウの既定をこちらにした

### 答えの質の比べ

文脈 64K・temperature 0・seed 1・max_tokens 8,192（needle は 4,096）・各問 1 回。問題はすべて自作で、採点は機械的です（コードは assert を実際に実行・答えの語を比べる）。

| 種類 | AD-IQ2_M | Fast mixB |
|---|---|---|
| コード 20 | 19/20 | **20/20** |
| 難しめのコード 10 | 7/10 | **9/10** |
| 日本語 30（読解・知識・算数） | 28/30 | 28/30 |
| 難しめの算数 10 | 10/10 | 10/10 |
| 形式の指定 10 | 10/10 | 10/10 |
| 画像 6 | 6/6 | 6/6 |
| needle 約 6 万・5 か所 | 5/5 | 5/5 |
| **合計 91 問** | **85/91** | **88/91** |

全 91 問の質問・正解・2 つのモデルの合否は [benchmarks/QUESTIONS.md](benchmarks/QUESTIONS.md) にあります。
| うち、答えを間違えた | 0 | 0 |
| うち、考える部分が上限 8,192 トークンで切れて答えが無い | 6 | 3 |
| perplexity 日本語（羅生門・蜘蛛の糸・13 塊） | 9.21 ± 0.38 | **8.29 ± 0.35** |
| perplexity 英語（シャーロック・ホームズの冒険の先頭 6 万字・31 塊） | 8.36 ± 0.22 | **7.59 ± 0.20** |
| ループ（長い創作・OpenCode と同じ temperature 1.0・3 回） | 3/3（同じ文の最多 306・37・46 回） | 2/3（13・10 回。3 回目はループせず） |

- 落とした問はすべて、間違いではなく「考える部分が上限までに終わらなかった」もの（AD: c04・r08・m08・h05・h08・h09、mixB: r08・r09・h05）
- mixB は考える量が少なめ（難しめのコードで 1 問平均 7,996 → 4,316 字）。入力処理の速さとあわせて、71 問（code・ja・instruct・image・needle）にかかった時間の合計は 2,098 秒 → 1,001 秒
- ループ: 長い創作を一度に書かせると、どちらも考える部分で上限（16,384 トークン）を使い切りやすい。AD は同じ文をくり返す形、mixB は考える部分の中で物語を書き進めてしまう・方針を決めかねる形だった

### どちらが何に向くか

- **長い入力を読ませる使い方（OpenCode などのエージェント・長い文書の要約・RAG）は Fast mixB。** 入力処理が 64K で 3.6〜5.7 倍、256K で 4.4〜5.4 倍速い（約 10 万トークンでは **6.4 倍**）。6 万トークンの最初のトークンまで 219 秒 → 39 秒、10 万トークンで 557 秒 → 87 秒。質の比べでも、上限で切れた問が少なかった（6 → 3）
- **短い会話・日本語の知識・算数・形式の指定・画像・needle だけなら差は小さい。** 生成の速さは 64K で mixB が少し速く（55.8 → 58.6 tok/s）、256K で AD が少し速い（49.0 → 45.1 tok/s）。質はどちらもほぼ満点
- **VRAM・RAM に余裕が欲しいときは AD-IQ2_M。** AD は 64K なら専門家を全部 GPU に置いて VRAM 9.9GB、配布物（公式 llama.cpp と Hugging Face の GGUF）だけで入れられる。mixB は 12GB をほぼ使い切る（64K で 11.5GB）
- **長い創作を一度に書かせるのは、どちらも向かない。** 短く区切って頼む

### 比べの注意

- **2 つは元のモデルが違います**（AtomicChat の Uncensored と nokeepai の Unbound）。差は「量子化の違い（AD は IQ2_M・約 8.1GiB、mixB は 3.39 ビット・約 10.3GiB）」と「元のモデルの違い」が混ざったもので、どちらが効いたかは分けられません。perplexity の差も、量子化の差だけとは言えません
- PC は 1 台（RTX 4070 SUPER 12GB）だけ。エンジンの引数は、それぞれ 12GB に入るいちばん速い形で、同じ引数ではありません
- 質の問題は各問 1 回（temperature 0・seed 1）なので、問ごとの当たり外れの幅は見ていません。難しめのコードの 2 問差などは、問を増やせば変わりえます
- 質の問題は自作で、91 問と少なめです。長い文脈の質は needle だけで、要約などの質は見ていません。256K の設定での質も見ていません
- mixB のエンジンは、測ったときは自分でビルドしたもの（CUDA 12.9.1）で、`setup.ps1` が落とすビルド済みのもの（CUDA 12.4）とは別のビルドです
- BF16 を基準にした KLD・top-1 一致は測っていません

## 必要なもの

| もの | 要るもの | 確かめ方 |
|---|---|---|
| OS | Windows 11（Windows 10 2004 以降でも動くはず。確かめたのは Windows 11） | `winver` |
| GPU | NVIDIA の **VRAM 12GB 以上**。ビルド済みのエンジンは **RTX 40 系（compute capability 8.9）専用**。ほかの世代は [エンジンを自分でビルドする](#2-エンジンを自分でビルドするrtx-40-系以外) | `nvidia-smi --query-gpu=name,memory.total,compute_cap --format=csv` |
| ドライバ | NVIDIA のドライバ **551.61 以降**（CUDA 12.4 が動くもの） | `nvidia-smi` の右上の Driver Version |
| RAM | 32GB を推奨（CPU に置く専門家の分。確かめたのは 32GB） | タスクマネージャー |
| ディスク | モデルの置き場に **約 12GB**、作業場に約 2.5GB（エンジン・Electron） | エクスプローラー |
| Python | **3.10 以降**（標準ライブラリだけを使う） | `python --version` |
| Node.js | LTS（npm で画面の部品 Electron を入れる） | `node --version` |
| Git | リポジトリを取ってくる・更新する | `git --version` |

足りないものは、次で入れられます（PowerShell。入れたら PowerShell を開き直す）。

```powershell
winget install Python.Python.3.12
winget install OpenJS.NodeJS.LTS
winget install Git.Git
```

## かんたんインストール

PowerShell（スタートメニューで「PowerShell」）で、1 段ずつ実行します。管理者の権限は要りません。

### 1. リポジトリを取ってくる

```powershell
cd D:\   # 置きたいドライブ・フォルダ（空きが 15GB 以上あるところ）
git clone https://github.com/GridJapan/gInkling2Mini-Fast-mixB-2-3bit.git
cd gInkling2Mini-Fast-mixB-2-3bit
```

- うまくいったか: `dir` に `setup.ps1`・`app`・`README.md` がある
- つまずいたとき: `git` が無いと言われたら、上の `winget install Git.Git` で入れて PowerShell を開き直す

### 2. setup.ps1 を実行する

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -DesktopShortcut
```

`setup.ps1` は次を順に行います。何度実行してもかまいません（済んだところは飛ばします）。

1. 前提を確かめる（Windows・GPU・ドライバ・VRAM・Python・Node.js・ディスクの空き）。**足りないものがあれば、何が足りないかを出して止まります**
2. 作業場 `workspace\` を作り、管理ウィンドウのアプリを写す（`workspace\` は Git の管理外）
3. [Hugging Face](https://huggingface.co/gj-tobisako/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF) から、モデルの本体（11.0GB）と画像用 mmproj（0.6GB）を `workspace\models\Inkling-2-Mini-Unbound-mixB\` に落とし、**大きさと SHA256** で確かめる（SHA256 は Hugging Face の API から取る）
4. エンジン（inkling-fast の llama-server）を [作者のリリース](https://github.com/hridaya423/llama.cpp/releases/tag/inkling-fast-4d46c81b8) から落とし、SHA256 で確かめて `workspace\engines\inkling-fast\` に展開する
5. 管理ウィンドウの部品（Electron 約 250MB）を npm で入れる
6. `-DesktopShortcut` を付けたら、デスクトップに「Inkling 2 Mini mixB 管理ウィンドウ」のショートカットを作る

| 落とすもの | 大きさ | SHA256 |
|---|---:|---|
| `Inkling-2-Mini-Unbound-mixB.gguf` | 11,043,480,544 B | `7fe0a9f1a5d2a8ec2dee3ac8fdbfadd2dcccadb7e45901620d4a1eec99916ea8` |
| `mmproj-Inkling-2-Mini-BF16.gguf` | 641,805,984 B | `e914997fe07fb2066bfdce855ec7275c15bc2b624e5423149f1027839593d9cb` |
| `llama-inkling-fast-win-cuda12.4-sm89-x64.zip`（hridaya423/llama.cpp のリリース `inkling-fast-4d46c81b8`） | 113,689,484 B | `db3730d6996e746f3c94a276dc5c3c9ae3604b26ac4348be44579ee1fcf5f14d` |
| `cudart-llama-bin-win-cuda-12.4-x64.zip`（同じリリース。CUDA 12.4 の実行時 DLL） | 396,429,015 B | `8915d2bf1ef174952262f8c5b76f052677ba1f8eab673b6ebb9cea1d38c58558` |

- エンジンのリリースは commit `4d46c81b8`（build 12620）。その後の `273fae833` までの違いは文書だけで、コードは同じです
- うまくいったか: 最後に緑で「準備ができました。」と、管理ウィンドウの開き方・API の場所が出る
- つまずいたとき:
  - 「足りないものがあります」→ 出た項目をそろえて、もう一度実行する
  - ダウンロードが途中で止まった → もう一度実行すれば続きから落とす
  - モデルをすでに持っている（別のフォルダにある）→ `-ModelDir <そのフォルダ>` を付ける。落とさずに、大きさと SHA256 だけ確かめてそのまま使う
  - 置き場所のオプション: `-Workspace <フォルダ>`（作業場）・`-ModelDir <フォルダ>`（モデル）。ポートを変えるなら `-ProxyPort 8242 -ServerPort 8243`

### 3. 管理ウィンドウを開く

デスクトップの「**Inkling 2 Mini mixB 管理ウィンドウ**」をダブルクリック（またはエクスプローラーで `workspace\Inkling-mixB-Manager.bat`）。黒い窓は出ません。初回は数秒かかります。

- うまくいったか: 管理ウィンドウが開き、「Inkling 2 Mini Fast mixB（画像対応）」にチェックが入っている（待機中）
- つまずいたとき: 開かない・エラーが出るときは [よくあるつまずき](#よくあるつまずき)

### 4. 確かめる

管理ウィンドウを開いたまま、PowerShell で:

```powershell
# モデルの一覧（すぐ返る）
Invoke-RestMethod http://127.0.0.1:8232/v1/models

# 質問（初回はモデルの読み込みに 10〜20 秒かかる）
$body = @{ model = 'inkling2_mixb'; max_tokens = 1500
           messages = @(@{ role = 'user'; content = '日本の首都はどこですか。一言で答えてください。' }) } | ConvertTo-Json -Depth 5
$r = Invoke-RestMethod http://127.0.0.1:8232/v1/chat/completions -Method Post -ContentType 'application/json; charset=utf-8' `
     -Body ([Text.Encoding]::UTF8.GetBytes($body))
$r.choices[0].message.content
```

- うまくいったか: `/v1/models` に `inkling2_mixb` が出て、質問に「東京」と返る。管理ウィンドウの右に「読み込み済み」と出る
- つまずいたとき: `content` が空 → `max_tokens` を増やす（考える分で使い切っている）。つながらない → 管理ウィンドウが開いているか

## 管理ウィンドウの使い方

| 画面の部分 | 意味 |
|---|---|
| 一番上の ● と文字 | 状態（緑＝動いている・灰＝待機・赤＝エラー） |
| ⚙ | 接続情報（API の場所・モデル名・API キー）のコピー、同じネットワークからの接続の許可、ポートの変更 |
| 常に前面 | 窓をほかの窓の上に出したままにする |
| 使用モデルのチェック | **チェック＝待機**。待機中は API の口だけが開いていて、依頼が来たらモデルを読み込む（初回 10〜20 秒）。**5 分使われなければメモリから降ろす**（API の口は残る）。チェックを外すと API の口も閉じる |
| 右の「読み込み済み ○GB」 | いまモデルがメモリにあるか |
| CPU・RAM・GPU 使用率・VRAM・グラフ | モデルの CPU・RAM と、GPU 全体の使用率・VRAM（ほかのアプリの分も入る） |
| モデル再起動 | モデルを止めて読み込み直す（設定を変えたあと） |
| 管理サーバー再起動 | 裏の管理サーバーだけ起動し直す（画面とつながらなくなったとき） |
| 管理サーバー停止 | モデルと管理サーバーを止める |
| アプリ再起動 | 全部を終了して開き直す |
| ×（窓を閉じる） | 「**メモリを解放して終了**」を選ぶと、モデル・API・管理サーバーが全部止まる |

- **使うたびに起動・使ったら停止**: モデルは依頼が来たときだけ読み込み、5 分使われなければ降ろします。窓を閉じれば全部止まります
- **置き去りを防ぐ**: 画面が無く、API の依頼も 10 分無ければ、管理サーバーは自分で終わります
- **専門家の置き場**: 起動のたびに GPU の空きを測り、入るだけの専門家を GPU に置きます（ログ `workspace\_internal\logs\manager.log` の「起動の見積もり」）

### 文脈の長さを選ぶ

既定は **256K**（長い会話・コードを読ませる用）。短い会話が中心で速さを取るなら **64K** にします。

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -ContextSize 65536    # 64K にする（256K に戻すなら 262144）
```

これは `workspace\_internal\model-settings\inkling2_mixb.json` に `"contextSize": 65536` を書くだけです（手で書いてもかまいません）。書いたら管理ウィンドウの「モデル再起動」で効きます。OpenCode を使うなら、OpenCode の `limit.context` も同じ値にします。

| 設定（`model-settings\inkling2_mixb.json`） | 意味 |
|---|---|
| `contextSize` | 文脈の長さ（65536 以下は KV q8_0、それより上は KV q4_0 になる） |
| `gpuExpertLayers` | GPU に置く専門家の層の数（既定 `"auto"`。読み込みに失敗するなら、ログの数より 2 少ない数を書く） |
| `proxyPort`・`serverPort` | API の口（既定 8232）と llama-server（既定 8233）のポート |
| `modelDir`・`engineDir` | モデル・エンジンの場所（既定は作業場の `models\…`・`engines\inkling-fast`） |

### 同じネットワークのほかの PC から使う

⚙ →「同一ネットワークから接続を許可（APIキー必須）」をオンにし、「適用して再起動」。ほかの PC からは `http://<この PC の IP>:8232/v1` に、⚙ の「接続情報をコピー」に入っている API キーを `Authorization: Bearer <キー>` で付けて送ります。同じ PC の中（127.0.0.1）からはキーは要りません。Windows のファイアウォールの許可を求められたら、プライベートのネットワークだけ許可します。

## OpenAI 互換 API の使い方

- 場所: `http://127.0.0.1:8232/v1`（管理ウィンドウが開いている間だけ）
- モデル名: `inkling2_mixb`
- API キー: 同じ PC の中からは不要（ツールが何か要求するなら `not-needed` など適当な文字）
- 使える: `/v1/models`・`/v1/chat/completions`（stream あり・画像は `image_url` に data URL）

### curl の例

```powershell
'{"model":"inkling2_mixb","max_tokens":1000,"messages":[{"role":"user","content":"Say hello in one word."}]}' | Set-Content -Encoding ascii body.json
curl.exe http://127.0.0.1:8232/v1/chat/completions -H "Content-Type: application/json" --data-binary "@body.json"
```

日本語を送るときは、PowerShell の `Invoke-RestMethod` で UTF-8 のバイトにして送るか（[確かめる](#4-確かめる) の例）、Python などから送ってください。

### OpenCode から使う

`%USERPROFILE%\.config\opencode\opencode.jsonc` に足します（無ければ作る）。

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "model": "localinklingfast/inkling2_mixb",
  "small_model": "localinklingfast/inkling2_mixb",
  "provider": {
    "localinklingfast": {
      "npm": "@ai-sdk/openai-compatible",
      "name": "Inkling 2 Mini Fast mixB (この PC)",
      "options": { "baseURL": "http://127.0.0.1:8232/v1" },
      "models": {
        "inkling2_mixb": {
          "name": "Inkling 2 Mini Fast mixB (この PC)",
          "tools": true,
          "attachment": true,
          "modalities": { "input": ["text", "image"], "output": ["text"] },
          // 管理ウィンドウの文脈の長さ（contextSize）とそろえる。64K にしたら 65536
          "limit": { "context": 262144, "output": 16384 }
        }
      }
    }
  },
  // 会話が 128K（262,144 の 50%）を超えたら、次の依頼の前に自動で圧縮する。
  // background は false にする（llama-server は 1 枠なので、裏の要約が会話のキャッシュを追い出し、読み直しになる）
  "compaction": { "auto": true, "background": false, "buffer": "50%" }
}
```

- 使い方: 管理ウィンドウを開いてから、OpenCode（Desktop か CLI）を普通に開きます。管理ウィンドウと OpenCode は連動しません（片方を閉じても、もう片方は閉じません）
- 256K のまま使い、128K で自動圧縮する形で、約 14 万トークンの会話が圧縮のあとも続けられることを確かめています

### OpenCode で確かめた結果（Windows 11・RTX 4070 SUPER・OpenCode 2.4.2）

![OpenCode Desktop から mixB に依頼し、ファイルを作ってテストを通したところ](docs/images/opencode-mixb-primes.png)

**動画（2 倍速・55 秒）**: [docs/images/opencode-mixb-agent.mp4](docs/images/opencode-mixb-agent.mp4) — 同じセッションで「is_prime(n) とその assert を足して実行し、一行で報告して」と続けて頼み、mixB が読み込み・Shell・編集を使って作業し、約 1 分 20 秒で「テストが通過しました」と答えるまで。[紹介のページ](https://gridjapan.github.io/gInkling2Mini-Fast-mixB-2-3bit/#opencode)ではそのまま再生できます。

*OpenCode Desktop の Build エージェントで、モデル「Inkling 2 Mini Fast mixB (この PC)」に、素数の関数とテストを書いて実行するよう頼んだところ（2026-11-29）。Shell 4 回・書き込み 1 回を使い、56 秒で「テストが通過しました」と答えた。できたファイルを手で実行しても `OK`（assert 6 個）だった。*

| 確かめたこと | 結果 |
|---|---|
| Desktop から依頼してファイルを作り、テストを実行させる（fizzbuzz・2026-11-28） | 35 秒で完了（Shell 3 回・書き込み 1 回）。できたファイルを手で実行して `OK`（assert 5 個） |
| 同じく素数の関数とテスト（2026-11-29・上の画像） | 56 秒で完了（Shell 4 回・書き込み 1 回）。手で実行して `OK`（assert 6 個） |
| 文脈 256K | 管理ウィンドウが mixB を `-c 262144` で起動し、llama-server の `/props` の `n_ctx` が 262144。OpenCode の `limit.context` と一致 |
| 128K での自動圧縮（`compaction.buffer: "50%"`） | 下の表 |
| スキルの一覧・ほかの常駐サーバー | OpenCode を普通に開くだけで、別の常駐サーバーや黒い窓は出ない |

128K での自動圧縮の確かめ（OpenCode の CLI から、Desktop と同じ設定・同じ常駐サーバーで、1 つのセッションを続けた）:

| ターン | 内容 | 入力のトークン | 時間 | 答え |
|---|---|---|---|---|
| 1 | 合言葉を伝える | 10,914 | 12 秒 | 了解 |
| 2 | 約 6.7 万トークンのファイルを付ける | 77,645 | 73 秒 | 正しい |
| 3 | もう 1 つ約 6.7 万トークンのファイルを付ける（見積もり約 14.4 万で 128K を超える） | 送る前に自動で圧縮（145,279 トークンを読んで要約 1,116 トークン）。その後の依頼は 11,469 | 127 秒（圧縮を含む） | 正しい |
| 4 | 合言葉を聞く | 12,523 | 62 秒 | 合言葉を正しく答えた |
| 5 | 2 つのファイルの行の数を聞く | 15,063 | 13 秒 | 正しい |

- OpenCode は、何もしなくても毎回、決まった指示（ツールの説明など）を約 1 万 1 千トークン送ります。最初の 1 回だけ読むのに時間がかかり（約 18〜33 秒）、2 回目からはキャッシュが効いて数十トークンだけ読みます
- 圧縮の点は「上限 − buffer」です（出力の上限は引かない）。256K の `"50%"` なら 131,072 トークン（128K）

## よくあるつまずき

| 起きたこと | 直し方 |
|---|---|
| setup.ps1 が「スクリプトの実行が無効」で動かない | `powershell -ExecutionPolicy Bypass -File .\setup.ps1` の形で実行する（設定は変えない） |
| setup.ps1 が「足りないものがあります」で止まる | 出た項目をそろえて、もう一度実行する |
| 「ビルド済みのエンジンは RTX 40 系専用」で止まる | [エンジンを自分でビルドする](#2-エンジンを自分でビルドするrtx-40-系以外) |
| 管理ウィンドウが開かない | `workspace\_internal\logs\` の `launcher.log`・`manager-launch.err.log`・`manager.log`・`manager-electron.log` を見る。Python・Node.js を入れたばかりならサインアウトして入り直す |
| 「管理サーバーが起動しません」 | ポート 8232 か 8233 をほかのアプリが使っている → `setup.ps1 -ProxyPort 8242 -ServerPort 8243` |
| 読み込みに失敗する・とても遅い | ほかのアプリ（ゲーム・動画・ブラウザ）が VRAM を使っている → 閉じてから「モデル再起動」。それでもだめなら `model-settings\inkling2_mixb.json` に `"gpuExpertLayers": 12` などを書く。ログは `logs\inkling2_mixb.server.log` |
| 応答の `content` が空 | 考える分（`reasoning_content`）で `max_tokens` を使い切っている → 増やす |
| 初回の応答が遅い | モデルの読み込み（10〜20 秒）。USB のドライブに置くと遅いので、モデルは内蔵の SSD に置く |
| ダウンロードが止まった | setup.ps1 をもう一度実行する（続きから落とす） |
| SHA256 が違う | 壊れたファイルは `.bad` の名前で退けてある。消してから、もう一度実行する |

## アンインストール

1. 管理ウィンドウを × →「メモリを解放して終了」で閉じる
2. デスクトップのショートカット「Inkling 2 Mini mixB 管理ウィンドウ」を消す
3. リポジトリのフォルダ（`workspace\` も中にある）を消す。`-ModelDir` で別の場所にモデルを置いたなら、そのフォルダも消す
4. 窓の位置の記録 `%APPDATA%\Inkling-mixB-Manager\` を消す

Python・Node.js・Git は、ほかで使わなければ「設定 → アプリ」から消します。レジストリやサービスは使っていません。

## このリポジトリの中身

```text
setup.ps1                    … かんたんインストール（前提の確かめ・モデルとエンジンのダウンロード・作業場・Electron・ショートカット）
app\                         … 管理ウィンドウのアプリ（setup が workspace\_internal\ に写す。起動のたびに新しい版を写す）
├─ setup-workspace.ps1       … 作業場を作る・最新にする
├─ ManagementServer\
│  ├─ manager-ui\manager.py  … 管理サーバー（Python 標準ライブラリだけ。画面・管理 API・OpenAI 互換の口・llama-server の起動と停止）
│  ├─ manager-ui\tests\      … テスト（python -m unittest discover -s app\ManagementServer\manager-ui\tests）
│  ├─ model-profiles\inkling2_mixb.json … モデルの登録（起動の引数・文脈の段・VRAM の見積もりの値）
│  └─ use-manager.py         … AI・試験の道具が「使う直前に起動し、使ったら止める」ための道具（start・stop・run・status）
└─ ManagementWindow\         … 画面（HTML・Electron）と起動・再起動のスクリプト、入口の Inkling-mixB-Manager.bat
scripts\                     … 自分で量子化する場合のビルド・量子化・確かめのスクリプト
benchmarks\                  … AD-IQ2_M との比べの生データ（速さ・答えの質・perplexity・ループ）・質の問題・測った道具
MODEL_CARD_TEMPLATE.md       … Hugging Face のモデルカードのひな形
docs\                        … 紹介のページ（GitHub Pages の元。index.html・style.css）
docs\images\                 … README と紹介のページの画像
workspace\                   … setup が作る作業場（Git の管理外）: _internal\・engines\inkling-fast\・models\・Inkling-mixB-Manager.bat
```

- 管理ウィンドウは、GridJapan の「ローカルLLM管理ウィンドウ for Windows ver1.0」から、モデルを mixB だけにして独立させたものです
- 更新: `git pull` のあと、管理ウィンドウを閉じて開き直せば、新しい版が作業場に写ります

## 「Fast」「mixB」「2-3bit」の意味

- **Fast**: `inkling-fast` ブランチ（CUDA のカーネルの融合・`--pad-exps` など）で動かす版、という意味
- **mixB**: `inkling-fast` の作者が [docs/inkling2-fast.md](https://github.com/hridaya423/llama.cpp/blob/inkling-fast/docs/inkling2-fast.md) で付けた、量子化の配合の名前。層ごとに型を混ぜる
- **2-3bit**: GPU で動かす専門家の層を 2〜3 ビットにする（下の表）。注意の層などは Q6_K なので、全体の平均は 3.39 ビット（10,520 MiB）

| 部分 | 型 |
|---|---|
| 専門家（下の 2 つ以外） | IQ2_S（約 2.5 ビット） |
| 専門家（ループする層 6〜17）と、層 18〜21 の down | IQ3_XXS（約 3.1 ビット） |
| 専門家（層 22〜23） | IQ4_NL（約 4.5 ビット） |
| 残り（注意の層など） | Q6_K |
| 埋め込み | Q8_0 |

**公式の llama.cpp では動きません。** inkling-fast（[hridaya423/llama.cpp の `inkling-fast` ブランチ](https://github.com/hridaya423/llama.cpp/tree/inkling-fast)）が要ります。

## 元にしたもの・ライセンス

**このリポジトリのコード（管理ウィンドウ・setup・scripts）は [MIT](LICENSE)** です。元にした llama.cpp・inkling-fast も MIT です。**モデル（重み）はこのリポジトリには入っていません。** Hugging Face の [gj-tobisako/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF](https://huggingface.co/gj-tobisako/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF) にあり、ライセンスは元の Unbound と同じ **Apache-2.0** です。

| もの | 場所 | ライセンス |
|---|---|---|
| 元のモデル | [thinkingmachines/Inkling-2-Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini) | モデルのページを確かめる |
| 検閲を外した派生 | [nokeepai/Inkling-2-Mini-Unbound](https://huggingface.co/nokeepai/Inkling-2-Mini-Unbound) | Apache-2.0 |
| その BF16 の GGUF | [bartowski/nokeepai_Inkling-2-Mini-Unbound-GGUF](https://huggingface.co/bartowski/nokeepai_Inkling-2-Mini-Unbound-GGUF) | Apache-2.0 |
| imatrix・mmproj | [ggml-org/Inkling-2-Mini-GGUF](https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF) | モデルのページを確かめる |
| エンジンと配合 | [hridaya423/llama.cpp `inkling-fast`](https://github.com/hridaya423/llama.cpp/tree/inkling-fast) | MIT（llama.cpp と同じ） |
| このリポジトリの mixB | [gj-tobisako/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF](https://huggingface.co/gj-tobisako/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF) | Apache-2.0 |

- imatrix は元のモデル（ggml-org）のものを、検閲を外した派生に使っている（Unbound 自身で作った imatrix ではない）
- 作者が元のモデル（検閲あり）で作った mixB は [hridya423/Inkling-2-Mini-12GB-GGUF](https://huggingface.co/hridya423/Inkling-2-Mini-12GB-GGUF) にある。作者の示す品質（KLD 0.048・top-1 一致 90.9%）は、その元のモデルでの値で、このリポジトリの Unbound 版の値ではない

## 自分で量子化する場合

ふつうは [かんたんインストール](#かんたんインストール) で Hugging Face から落とせば足ります。ここからは、mixB を自分で作るときの手順です。

### 0. 要るもの

- Windows 11・NVIDIA の GPU（12GB）・新しめのドライバ
- Visual Studio Build Tools 2022（C++ のツール。CMake と Ninja が付いてくる）
- Python 3.10 以降・git・curl
- ディスクの空き 70GB 以上（BF16 が約 49 GiB）

### 1. 重みを落とす

```powershell
# 作業の場所（例。空きのあるドライブにする）
$W = "D:\models\inkling-mixB"; mkdir "$W\src" -Force
curl.exe -fL -C - -o "$W\src\nokeepai_Inkling-2-Mini-Unbound-bf16.gguf" https://huggingface.co/bartowski/nokeepai_Inkling-2-Mini-Unbound-GGUF/resolve/main/nokeepai_Inkling-2-Mini-Unbound-bf16.gguf
curl.exe -fL -o "$W\src\imatrix.gguf" https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF/resolve/main/imatrix.gguf
curl.exe -fL -o "$W\src\mmproj-Inkling-2-Mini-BF16.gguf" https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF/resolve/main/mmproj-Inkling-2-Mini-BF16.gguf
```

確かめ方: 大きさが Hugging Face のページの値と同じで、ファイルの頭が `GGUF`（BF16 は 52,226,509,952 バイト）。

### 2. エンジンを自分でビルドする（RTX 40 系以外）

量子化には `llama-quantize`（`--pad-exps` 付き）が要ります。ビルド済みの zip（RTX 40 系用）にも入っていますが、ほかの世代の GPU で動かすなら、ここでビルドします。

```powershell
git clone -b inkling-fast https://github.com/hridaya423/llama.cpp D:\build\llama.cpp-inkling-fast
```

CUDA Toolkit は、インストールせずに NVIDIA 公式の部品ごとの ZIP（https://developer.download.nvidia.com/compute/cuda/redist/ ・`redistrib_12.9.1.json`）から、次の 5 つを 1 つのフォルダ（例 `D:\build\cuda\12.9`）に展開しても使えます。SHA256 は JSON の値で確かめます。

- cuda_nvcc・cuda_cudart・libcublas・cuda_cccl・**cuda_nvml_dev**（これが無いと `nvml.h` が無くてビルドが止まる）

ビルドは [scripts/build-inkling-fast.bat](scripts/build-inkling-fast.bat)（先頭の 4 つの値（Build Tools・CUDA・ソースの場所・`ARCH`）を自分の PC に合わせて直す）。約 5 分。

確かめ方: `build\bin\llama-quantize.exe --help` に `--pad-exps` が出る。

**管理ウィンドウで使うとき**は、ビルドした bin と CUDA の bin を setup に渡します（中身を `workspace\engines\inkling-fast\` に写す）。

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -EngineDir D:\build\llama.cpp-inkling-fast\build\bin -CudaBinDir D:\build\cuda\12.9\bin
```

### 3. mixB に量子化する

[scripts/quantize-mixB.bat](scripts/quantize-mixB.bat)（先頭の 3 つの場所を直す）。i7-14700F・20 スレッドで約 33.5 分。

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

管理ウィンドウで使うなら、できたファイルと mmproj を 1 つのフォルダに置き、`setup.ps1 -ModelDir <そのフォルダ>` を実行します（大きさと SHA256 が Hugging Face のものと違えば止まるので、自分で作ったものは `workspace\_internal\model-settings\inkling2_mixb.json` に `"modelDir"` を手で書きます）。

llama-server を直接動かすなら:

```powershell
# inkling-fast の bin と CUDA の bin を PATH に足してから
llama-server -m Inkling-2-Mini-Unbound-mixB.gguf --mmproj mmproj-Inkling-2-Mini-BF16.gguf --no-mmproj-offload `
  -ngl 99 -fa on --jinja -c 65536 -b 512 -ub 512 -ctk q8_0 -ctv q8_0 -t 8 -np 1 `
  -ot "blk\.(22|23)\.ffn_.*_exps=CPU" --host 127.0.0.1 --port 8080
```

[scripts/run_mixb_test.py](scripts/run_mixb_test.py)（先頭の場所を直す）は、起動 → 短い質問・画像・200 字の説明で応答と速さを見る → 止める、を行います。

- 読み込みが遅いとき（USB のドライブなど）は、モデルを内蔵の NVMe に置く。`--load-mode none`（`-lm none`）で RAM の使用も減る

## Hugging Face に上げる場合

1. **アカウント**: https://huggingface.co/join で作る（メールの確認まで）
2. **アクセストークン**: Settings → Access Tokens → Create new token。種類は **Write**（または上げ先のリポジトリだけに書ける Fine-grained）。**トークンは誰にも見せない・Git に入れない・チャットに貼らない**

   ![書き込み用トークンを作る画面](docs/images/hf-create-write-token.png)

3. **CLI を入れてログイン**（トークンは、このコマンドが聞いてきたときに自分で貼る）
   ```powershell
   pip install -U "huggingface_hub[cli]"
   hf auth login
   hf auth whoami
   ```
4. **モデルのリポジトリを作る**（`<ユーザー名>` は自分の Hugging Face の名前。画面の New → Model でも作れる）
   ```powershell
   hf repo create <ユーザー名>/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF --repo-type model
   ```

   ![モデルのリポジトリを作る画面](docs/images/hf-create-model-repo.png)

5. **モデルカードを用意する**: [MODEL_CARD_TEMPLATE.md](MODEL_CARD_TEMPLATE.md) を `README.md` という名前で写し、`<…>` を埋める。**検閲を外したモデルであること・inkling-fast が要ること・元のモデルとライセンス**を必ず書く
6. **上げる**（10GB を超えるファイルも、そのまま上げられる）
   ```powershell
   hf upload <ユーザー名>/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF .\README.md README.md
   hf upload <ユーザー名>/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF D:\models\inkling-mixB\Inkling-2-Mini-Unbound-mixB.gguf Inkling-2-Mini-Unbound-mixB.gguf
   hf upload <ユーザー名>/Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF D:\models\inkling-mixB\src\mmproj-Inkling-2-Mini-BF16.gguf mmproj-Inkling-2-Mini-BF16.gguf
   ```
7. **確かめる**: モデルのページでファイルの大きさが手元と同じか、`hf download` で落とし直して起動できるか

## 謝辞

量子化の配合（mixB）と高速化のエンジンは [hridaya423](https://github.com/hridaya423) の `inkling-fast` によるもの。検閲を外した派生は [nokeepai](https://huggingface.co/nokeepai)、GGUF は [bartowski](https://huggingface.co/bartowski) と [ggml-org](https://huggingface.co/ggml-org) によるもの。
