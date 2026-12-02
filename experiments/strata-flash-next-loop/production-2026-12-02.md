# Flash-Next in production, December 2, 2026

During the picker trial Discord used **Quick Normal** (one pass, xhigh thinking) for ordinary conversations. Kobe OpenCode defaulted to **Coding** (two passes, xhigh). All four presets appeared in both clients. Quick Fast and Quick Normal share an engine process. Moving between one, two and three passes reloads the engine when the next request arrives. Experimental selected three passes. [Picker, exact model IDs and build](README.md#production-rollout)

The measurements below are selected live requests on the same 128 GB Ryzen AI Max+ 395. Both builds used Strata v0.2.23 with cache patches 7382 and 7346, Flash-Next UD-Q4_K_XL, 16,384-token prefill chunks, INT8 KV and DFlash2. One pass on the new binary runs with the adapter omitted. The CSV records each engine request, including the number of tokens actually read. Private conversation text is omitted. [24 request records](production-2026-12-02.csv)

## One-pass speed and tool follow-ups

| Live request | Prompt tokens | Reused | Prefill | Generation |
| --- | ---: | ---: | ---: | ---: |
| Previous engine, already loaded | 85,596 | 0 | 64.16 s · 1,334.0 tok/s | 39.9 tok/s |
| Quick Normal, first request after loading | 85,612 | 0 | 72.05 s · 1,188.3 tok/s | 44.7 tok/s |
| Same Discord turn, first tool follow-up | 85,822 | 85,770 | 0.56 s · 52 tokens read | 50.1 tok/s |
| Same Discord turn, second tool follow-up | 86,146 | 86,006 | 0.46 s · 140 tokens read | 41.3 tok/s |
| Later request, one-pass engine already loaded | 53,444 | 0 | 39.59 s · 1,349.9 tok/s | 53.2 tok/s |

The two 85K prompts differed by 16 tokens in length. Quick Normal had 10.9% lower prefill throughput and took 7.88 s longer. Its model load took another 95 s before prefill began. The first visible Discord reply arrived 191 s after the incoming message. Across the next two model calls, 99.94% and 99.84% of the prompt was reusable.

The driver reported 4.449 s of GPU pauses during the first Quick Normal request while Linux moved memory used by the GPU. Strata samples this counter across prefill **and** generation. It can account for at most 4.449 s of the prefill difference. The older 85K request was the 21st on its engine process and had no reported pause. The different prompts, first-request conditions and single observation per build leave a persistent one-pass slowdown unresolved. The later 53K result is a separate observation at a shorter context.

We added Fateev’s recurrent implementation and the HIP port, including the FP32 GEMM mapping, directly to our existing cache-patched Strata source and rebuilt the engine. Quick Normal and Coding now use that same executable. The 85K comparison is between our build before this change and its one-pass mode after the change. Quick Normal starts that executable without either loop argument. Loading the adapter and its 210 hooks was observed on the two-pass launch. A difference in the fork's one-pass execution path remains a plausible explanation to test. The [identical 1,436-token fixture](receipts.json) gave 954 tok/s on the previous build and 1,002 on the fork, one run each. That short sample carries little weight for an 85K decision. [Picker launch arguments](https://github.com/LeoStehlik/Strata/blob/b2df5fb0cf0b20b84c321f095ec49a257db209d9/terminal/serve/loop_modes.py#L60-L68) · [Engine adapter load](https://github.com/LeoStehlik/Strata/blob/6f09a626f1d067096a88e3c590e04ba2238918da/engine/src/program/generate.cpp#L5873-L5888)

## Two-pass sessions and compaction

| Coding request | Prompt tokens | Reuse | Prefill | Generation |
| --- | ---: | ---: | ---: | ---: |
| Long conversation, first full read | 172,064 | 0% | 215.62 s · 798.0 tok/s | 26.2 tok/s |
| First request after compaction | 43,178 | 0% | 52.13 s · 828.3 tok/s | 31.9 tok/s |
| Next continuation | 59,152 | 75.7% | 18.34 s · 14,388 tokens read | 33.5 tok/s |
| Following continuation | 63,897 | 93.0% | 5.95 s · 4,472 tokens read | 33.7 tok/s |
| Separate long request | 215,165 | 0% | 271.45 s · 792.7 tok/s | 30.9 tok/s |

Between the 172K read and compaction, the 12 consecutive continuations reused **2,190,773 of 2,211,879 prompt tokens (99.05%)**. Together they read 21,106 new tokens in 38.90 s. The two full reads at 172K and 215K both delivered about 795 tok/s prefill. The generation samples span different outputs and draft acceptance rates, so they cannot establish a decode curve by context depth. [Per-request counts and draft acceptance](production-2026-12-02.csv)

OpenClaw recorded **8m16s** from its compaction attempt to success. The two engine requests in that window spent **47.19 s on prefill** and **441.77 s generating 15,806 tokens**. Generation consumed about 89% of wall time. The 52.13 s full read happened **after** compaction succeeded. A quicker summary preset might shorten the wait, but a prefill-only improvement addresses a small share of this episode. A pass-count change would also incur engine reloads and use a separate cache.

## Measurements for a future loop trial

1. **Compare steady-state traffic with the restored production baseline.** Group long one-pass requests by prompt length, prefix reuse and whether the model was already loaded. Record sample counts, median prefill, reload time and any GPU pauses. On tool turns, report new tokens read and prefill milliseconds. Those are the quantities the user actually waits for.
2. **Keep the 11% gap open as a possible fork regression.** If it persists on long, low-reuse traffic, use one fixed 65,536-token prompt. Compare the previous cache-patched source (`eee57f1`) against its loop-fork descendant (`6f09a62`) in one-pass mode. Build both with the same compiler, flags and HIP libraries. Hold weights, KV format, chunk size, drafter and power settings fixed. Alternate the binaries across repeated runs with the model resident and zero reused prompt tokens. Record first-after-load runs separately, plus median, spread and GPU pauses for each arm. These two arms measure the fork effect. A third arm using the **same fork binary** with two passes measures the incremental adapter and recurrence cost.
3. **Use natural compactions and coding sessions to decide what merits work.** Track time generating the summary, the first post-compaction prefix hit, and decode beyond 128K alongside draft acceptance. If full rereads recur, compare the tokenized static prefix and checkpoint selection before changing the cache. A Quick Fast summary trial would need to measure total wall time including mode changes and verify that the summary retains decisions and outstanding work. For Coding, judge any quality gain by completed tasks, tool correctness and reviewer rework.

The [controlled fixture](README.md#results-on-december-2-2026) remains the reference for checkpoint correctness and the one-pass versus two-pass speed comparison.

## Why the picker was withdrawn

The three-host trace matches 12 model calls across Strata, Discord and OpenCode. It includes the failed Git continuation, four alternating worker reloads, the 73 ms WrenLore tool execution and a successful post-rollback page creation. [UTC timeline and per-turn logs](interleaved-clients-2026-12-02.md)

Discord remained usable during the trial. Leo reported that the main annoyance there was waiting for long prompts to prefill. The reason for rolling back was OpenCode on Kobe, where a coding session stopped mid-task and needed manual intervention. For a simple WrenLore MCP action in OpenCode, Leo observed a wait of several minutes with the loop build and only a few seconds with the original engine. Those are approximate end-to-end waits as experienced in the client. The trace below documents a separate tool continuation that required a retry.

The operational failure was a tool conversation ending during a model switch. At 20:57:36 UTC, the two-pass worker finished generating a Git tool call. OpenCode recorded the shell command as completed. Strata started reloading one pass at 20:57:38. OpenCode recorded a terminal engine-starting error at 20:59:14 while attempting its continuation. The one-pass worker became ready at 20:59:33. The successful tool action was already complete. The model failed to continue from its result.

1. **Request admission during a reload.** On the chat route, request preparation checks the worker's context size before the request reaches the inference queue. A starting worker can report zero, which raises `EngineStarting`. The keepalives for the request that initiated the switch do not protect another client at this earlier step. For a future fix, test two clients, a completed tool call and a pass switch. The waiting continuation should survive, run once with its selected preset and publish its result. Also exercise client cancellation and an actual worker startup failure. [Preparation guard](https://github.com/LeoStehlik/Strata/blob/b2df5fb0cf0b20b84c321f095ec49a257db209d9/terminal/serve/server.py#L5866-L5875) · [Worker switch](https://github.com/LeoStehlik/Strata/blob/b2df5fb0cf0b20b84c321f095ec49a257db209d9/terminal/serve/server.py#L5071-L5091)
2. **The cost of sharing one worker.** The picker unloads the worker to change pass count. Later, a switch to two passes took 144 s from load start to readiness. The next 103,425-token prompt reused zero tokens and spent another 125.56 s on prefill. A concurrent review helper also consumed the slot for an uncached 68,536-token request (83.19 s prefill). Capture queue wait, reload time, reused tokens and time to the next tool action separately. Keep cache identities isolated by pass count. [Pass selection and unload](https://github.com/LeoStehlik/Strata/blob/b2df5fb0cf0b20b84c321f095ec49a257db209d9/terminal/serve/loop_modes.py#L54-L78)
3. **One-pass performance.** The 85K result above warrants the matched 64K test before profiling kernels. Quick Normal omitted the adapter argument. Whether the compiled one-pass path has measurable overhead remains open.

The original non-loop executable, Control entry point and profile were restored. The production endpoint advertises the canonical model ID. The loop source, binary and picker configuration are retained for a future maintenance window.
