# RC16 · LongBench v2 and long-context checks

These are local engineering checks on IronClad Dual Qwen4 35B A3B Q6_K with DFlash2, FP16 KV, a single session and GPU text prefill. The test machine ran Windows on a Ryzen AI Max+ 395 with Radeon 8060S. The full benchmark contains 503 questions. We report each small group separately because they overlap and the prompts changed during development.

## Direct-answer baseline

The [LongBench v2 evaluation](https://github.com/THUDM/LongBench/tree/2e00731f8d0bff23dc4325161044d0ed8af94c1e) used the [original dataset](https://huggingface.co/datasets/zai-org/LongBench-v2/tree/2b48e494f2c7a2f0af81aae178e05c7e1dde0fe9), the upstream zero-shot prompt and answer parser, temperature 0.1, seed 42, no chain-of-thought and at most 128 output tokens. The run stopped after 23 of the planned 50 cases. Six answers were correct. Two unparseable responses counted as errors. Three documents exceeded the available window and retained text from both ends. One of those three was correct.

Before the final sampler fix, the long-context build processed 999,841, 999,496 and 999,499 input tokens on these three cases. It used the same weight transfer policy as the release, with a 516,096-row initial ceiling, 17 eligible layers and a one-million-token context. Memory admission can reduce the initial resident size or refuse a configuration. The limit covers input and output together. The speed trial stopped below 30 tokens/s on 949,975 input tokens. It was a separate repetitive counting task.

## Reasoning enabled

Each stage required at least two correct answers, three parseable responses and positive reasoning-token counts on all three cases to advance. The model template renders medium and high as high. Stage A used a 1,024-token reasoning budget. The hard stages used 4,096. All used a separate allowance of 256 additional tokens and the upstream answer parser. The table gives zero-based dataset indices.

| Stage | Correct | Method |
| --- | ---: | --- |
| A | 3/3 | Three easy cases already used in the baseline |
| B | 1/3 | Hard cases, full document |
| B revised | 2/3 | Same cases with the question and a verification instruction before the full document |
| C | 2/3 | Revised prompt on new hard cases with longer documents |
| D | 1/3 | Revised prompt on three additional long hard cases |

The revised prompt leaves the official question, options and document in place. It adds the question at the beginning and asks the model to check the order of the evidence, exceptions and negations. This is a prompt experiment. To opt in on the chat API, set `gufo_focus_question` to the question already included in the final user message. The gateway leaves ordinary requests unchanged. The gain on B is not an independent estimate because the same cases were used to decide whether to change the prompt.

| Dataset index | Input tokens | Requested effort | Reasoning tokens | Correct |
| ---: | ---: | --- | ---: | --- |
| 271 | 24,697 | medium | 750 | yes |
| 387 | 28,996 | medium | 485 | yes |
| 363 | 30,723 | medium | 464 | yes |
| 196 | 33,633 | xhigh | 2,209 | no |
| 456 | 45,141 | xhigh | 1,553 | yes |
| 268 | 58,105 | xhigh | 430 | no |
| 196 | 33,705 | xhigh | 4,096 | yes |
| 456 | 45,206 | xhigh | 1,332 | yes |
| 268 | 58,177 | xhigh | 414 | no |
| 94 | 139,422 | xhigh | 1,944 | yes |
| 257 | 123,067 | xhigh | 4,096 | no |
| 68 | 148,674 | xhigh | 934 | yes |
| 458 | 193,620 | xhigh | 2,624 | no |
| 0 | 295,983 | xhigh | 301 | yes |
| 227 | 356,938 | xhigh | 4,028 | no |

## Output constraint check

The third case in stage D reached the output limit without a parseable choice. A separate retry at 356,988 input tokens with the same question, a JSON schema and an xhigh effort budget produced the correct letter with 4,096 reasoning tokens. We retained the original stage D score and stopped increasing length. No score was selected from multiple attempts.

## Regression and rejected approaches

An earlier hard development group scored 0/3 with high effort. Selecting passages and constraining the output to JSON did not improve it. Two-stage evidence collection also scored 0/3. Neither became a default. In one JSON request the original sampler closed a thinking block immediately. The same 8,517-token input and seed used 42 reasoning tokens after the fix and returned valid JSON, although the answer remained wrong.

The sampler now excludes immediate closure, control tokens and whitespace from the first draw of a newly opened, positively budgeted Qwen4 reasoning block. It uses a temporary copy of the logits. The first-token preview and actual decoding use the same path. This tests that reasoning starts, not that it is sufficient. No reference-engine comparison was run on LongBench v2.
