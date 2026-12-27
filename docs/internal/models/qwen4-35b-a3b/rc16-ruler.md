# Gufo EVO-X3 RC16 · Long-context quality

On December 27, 2026, an experimental RC16 build earned full credit on **25/25 selected [RULER](https://github.com/NVIDIA/RULER) cases**. The longest input contained 899,959 tokens. This local sample covers three of RULER’s 13 tasks. Only two prompts used a 900k window, so the results cannot establish general accuracy at that length.

[Per-request data](rc16-ruler.csv) · [RULER paper](https://arxiv.org/abs/2404.06654) · [Task definitions](https://github.com/NVIDIA/RULER/blob/db43f92ff634bbce1c33d1fb15858aec4bba509a/scripts/synthetic.yaml)

## Cases with full credit

| Window (tokens) | Number retrieval | UUID lookup | Variable tracking | Total |
| ---: | ---: | ---: | ---: | ---: |
| 8,192 | 4/4 | 4/4 | 4/4 | 12/12 |
| 32,768 | 2/2 | 2/2 | 2/2 | 6/6 |
| 131,072 | 1/1 | 1/1 | 1/1 | 3/3 |
| 260,000 | — | 1/1 | — | 1/1 |
| 500,000 | — | — | 1/1 | 1/1 |
| 900,000 | — | 1/1 | 1/1 | 2/2 |

A dash means no case was run. The window includes room for the answer. The CSV records actual input lengths.

- **UUID lookup** scored 100% on 897,076 input tokens. The target value began at token offset 844,223 among 11,669 key-value pairs.
- **Variable tracking** scored 100% on 899,959 input tokens. The task asked for five variable names linked by four assignments. The assignments spanned roughly 10% to 90% of the text by character position.
- **Answer format** matched the expected first line on 25/25 cases after stripping outer spaces, tabs, periods and colons. The model often continued writing after the answer. RULER’s substring score allows extra text.

## What changed when experts shared memory?

A separate check compared the complete pre-sampling logits with all experts resident and with three layers sharing their buffers. All 248,320 logits matched at each of 44 identical prefixes, ranging from 11 to 16,588 tokens. Maximum absolute difference was zero.

Both 900k runs reached 13 shared layers. We checked the answers at that depth, without a second fully resident run. The short-prefix comparison cannot establish numerical equivalence at 900k. No cross-engine RULER comparison was performed.

## Test configuration

- AMD Ryzen AI Max+ 395, Radeon 8060S (gfx1151), Windows x64, one session.
- IronClad Dual Qwen4 35B A3B Q6_K, DFlash2, FP16 KV, GPU text prefill. The diagnostic executable recorded the input token IDs and raw logits.
- Experimental dynamic memory pool with 17 eligible layers, block reads of GGUF weights, a 1,000,000-token allocation and an initial resident limit of 516,096 positions. These results apply to the experimental build, separate from the EVO 2 installer.
- The initial 900k launch with automatically sized buffers reported a GPU device loss before any answer. We restarted with the configuration above and ran the complete 25-case sample from scratch.
- NVIDIA RULER revision [db43f92](https://github.com/NVIDIA/RULER/tree/db43f92ff634bbce1c33d1fb15858aec4bba509a), tasks `niah_single_1`, `niah_multikey_3` and `vt`. We used the upstream generators, the base template with answer prefix, seed 42 and a tokenizer adapter for the local GGUF.
- Greedy completion, seed 10, with zero prompt tokens reused across requests. Output limits were 128 tokens for retrieval and 30 for variable tracking. Timings include diagnostic work. The two longest requests generated 128 and 30 tokens at 32.6 and 23.8 tokens/s, respectively. These rates are specific to those outputs.
- The [scoring function](https://github.com/NVIDIA/RULER/blob/db43f92ff634bbce1c33d1fb15858aec4bba509a/scripts/eval/synthetic/constants.py) counts the fraction of target values present in each response, ignoring case. The first-line check is an additional local measure.
- The CSV includes SHA-256 digests of the input token IDs as little-endian 32-bit integers. It excludes prompts, model output and local paths.
