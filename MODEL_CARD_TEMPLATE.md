---
license: apache-2.0
base_model: nokeepai/Inkling-2-Mini-Unbound
base_model_relation: quantized
tags:
  - gguf
  - inkling2
  - uncensored
  - mixB
  - inkling-fast
pipeline_tag: image-text-to-text
---

# Inkling-2-Mini-Unbound-Fast-mixB-2-3bit-GGUF

> **WARNING: This is an uncensored (abliterated/unbound) derivative.** It does not refuse illegal or harmful requests. You are responsible for how it is used.
>
> **注意: 検閲を外した派生モデルです。** 違法・有害な依頼も断りません。使い方の責任は使う人にあります。

`<ユーザー名>` が、[nokeepai/Inkling-2-Mini-Unbound](https://huggingface.co/nokeepai/Inkling-2-Mini-Unbound) を、[hridaya423/llama.cpp `inkling-fast`](https://github.com/hridaya423/llama.cpp/tree/inkling-fast) の **mixB** という配合（GPU で動かす専門家の層を 2〜3 ビット）で量子化したものです。

**`inkling-fast` ブランチの llama.cpp が必要です（`--pad-exps` で作ったため、公式の llama.cpp では動きません）。**

## Files

| File | Size | Notes |
|---|---|---|
| `Inkling-2-Mini-Unbound-mixB.gguf` | 11,043,480,544 bytes (10,520 MiB, 3.39 BPW avg) | experts IQ2_S / IQ3_XXS (loop layers 6-17, down 18-21) / IQ4_NL (22-23), others Q6_K, token embedding Q8_0 |
| `mmproj-Inkling-2-Mini-BF16.gguf` | 641,805,984 bytes | vision projector, from [ggml-org/Inkling-2-Mini-GGUF](https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF) |

## How it was made

- Source: `nokeepai_Inkling-2-Mini-Unbound-bf16.gguf` from [bartowski/nokeepai_Inkling-2-Mini-Unbound-GGUF](https://huggingface.co/bartowski/nokeepai_Inkling-2-Mini-Unbound-GGUF)
- imatrix: `imatrix.gguf` from [ggml-org/Inkling-2-Mini-GGUF](https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF) (computed on the original model, not on Unbound)
- Engine: `inkling-fast` @ `273fae833`
- Command:

```
llama-quantize --pad-exps --imatrix imatrix.gguf \
  --token-embedding-type q8_0 --output-tensor-type q6_k \
  --tensor-type "blk\.(22|23)\.ffn_.*_exps=iq4_nl" \
  --tensor-type "blk\.(6|7|8|9|10|11|12|13|14|15|16|17)\.ffn_.*_exps=iq3_xxs" \
  --tensor-type "blk\.(18|19|20|21)\.ffn_down_exps=iq3_xxs" \
  --tensor-type "ffn_.*_exps=iq2_s" \
  nokeepai_Inkling-2-Mini-Unbound-bf16.gguf Inkling-2-Mini-Unbound-mixB.gguf Q6_K
```

## Run

```
llama-server -m Inkling-2-Mini-Unbound-mixB.gguf --mmproj mmproj-Inkling-2-Mini-BF16.gguf --no-mmproj-offload \
  -ngl 99 -fa on --jinja -c 65536 -b 512 -ub 512 -ctk q8_0 -ctv q8_0 -np 1 \
  -ot "blk\.(22|23)\.ffn_.*_exps=CPU"
```

## Measured (one machine, one run each)

`<GPU・OS・ドライバ>`: 64K context — VRAM ~11.5 GB, decode ~58 tok/s, prompt ~1,500-1,750 tok/s. 256K context (KV q4_0, -ub 512, some experts on CPU) — decode ~45 tok/s, prompt ~1,400 tok/s.

The KLD / top-1 figures published for mixB by the `inkling-fast` author were measured on the original (censored) model, not on this Unbound derivative.

## Credits

Recipe and engine: [hridaya423](https://github.com/hridaya423). Unbound derivative: [nokeepai](https://huggingface.co/nokeepai). Original model: [thinkingmachines/Inkling-2-Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini). GGUFs: [bartowski](https://huggingface.co/bartowski), [ggml-org](https://huggingface.co/ggml-org). License: Apache-2.0 (follow the base models' licenses).

## Integrity / 安全について（マルウェア等）（2026-11-29）

A malware campaign uploaded GGUF files that pretend to be an "uncensored Inkling 2 Mini" (e.g. `Mir2k/Inkling-2-Mini-Uncensored-GGUF`, now disabled by Hugging Face). They hide a Windows RAT **after the end of the tensor data** and change the **chat template** so the model prints a PowerShell one-liner. **This repository is not related to that campaign.** Check the files yourself:

「無検閲の Inkling 2 Mini」を名乗り、GGUF の**末尾に Windows の RAT を隠し**、**チャットのテンプレート**で PowerShell のコマンドを出させるマルウェア入りのモデル（例 `Mir2k/Inkling-2-Mini-Uncensored-GGUF`。Hugging Face が無効化済み）が報告されています。**このリポジトリはそれとは関係ありません。** 次の値で確かめてください。

| File | Size (bytes) | SHA256 |
|---|---|---|
| `Inkling-2-Mini-Unbound-mixB.gguf` | 11,043,480,544 | `7fe0a9f1a5d2a8ec2dee3ac8fdbfadd2dcccadb7e45901620d4a1eec99916ea8` |
| `mmproj-Inkling-2-Mini-BF16.gguf` | 641,805,984 | `e914997fe07fb2066bfdce855ec7275c15bc2b624e5423149f1027839593d9cb` |

- Checked before upload: the end of the last tensor equals the file size (**0 trailing bytes**, no `MZ`/PE header after the tensors), and the chat template contains no `powershell`, `pwsh`, `iex`, `cmd.exe`, `Start-Process`, download commands, etc. / 上げる前に、最後のテンソルの終わり＝ファイルの大きさ（**末尾の余り 0 バイト**・テンソルの後ろに実行ファイルの印なし）と、テンプレートに PowerShell・cmd.exe・ダウンロードの命令などが無いことを確かめた
- Sources used: `bartowski/nokeepai_Inkling-2-Mini-Unbound-GGUF` (BF16) and `ggml-org/Inkling-2-Mini-GGUF` (imatrix, mmproj) only, checked the same way / 元にしたのは上の 2 つだけで、同じ方法で確かめた
- **Do not run commands the model prints that have nothing to do with what you asked.** In particular, a PowerShell line at the start of every reply, or commands that read the model file (.gguf), decode Base64, or download and execute something, are the trick used by the fake models. When you use it as a coding agent (OpenCode etc.), set unknown commands to require confirmation.
- **頼んだ作業と関係のないコマンドを、モデルが出してきたら実行しないでください。** とくに、返事の頭に毎回 PowerShell が付く、モデルのファイル（.gguf）を読み出す、Base64 を戻す、ダウンロードして実行する、といったコマンドは、偽物のモデルが使う手口です。コーディングエージェント（OpenCode など）で使うときは、知らないコマンドは確認してから実行する設定にしておくと安心です。

Windows (PowerShell):

```powershell
Get-FileHash .\Inkling-2-Mini-Unbound-mixB.gguf -Algorithm SHA256
```
