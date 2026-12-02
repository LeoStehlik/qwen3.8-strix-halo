# When Discord and OpenCode shared the loop engine

On December 2, Discord requested Quick Normal (one pass) while OpenCode and its review helper requested Coding (two passes). Tiercel ran one worker. The logs show two distinct effects: an OpenCode tool continuation failed during a switch to Discord, and a later successful OpenCode MCP action waited minutes for inference. Its tool wrapper ran in **73 ms**.

All times are **UTC**. Add one hour for CET. Discord A and B label two separate conversations. The sequence numbers below are local transcript positions. [Matched model turns and tool timings](interleaved-client-turns.csv) · [Worker switches, client inputs and failures](interleaved-client-events.csv)

## 1. A successful Git command followed by a failed continuation

| UTC | Event |
| --- | --- |
| 20:45:53 / 20:47:58 | Discord A recorded the start of its one-pass assistant message. OpenCode then received the user's Git sync and code-review request. These are client timestamps. |
| 20:51:19.590 → 20:52:57.971 | Tiercel switched to two passes. OpenCode turn 5870 read 215,165 tokens with zero reuse. Prefill took 271.45 s. |
| 20:57:36.684 | Strata finished the 223-token tool call. OpenCode recorded 83 output plus 140 reasoning tokens. |
| 20:57:36.702 → 20:57:38.661 | The Git shell tool ran successfully on Kobe in **1.959 s**. It checked the checkout, fetched the remote and compared revisions. |
| 20:57:38.348 | While that shell command was finishing, Strata started switching back to **one pass**. |
| 20:59:14.421–.424 | OpenCode's continuation (5880) ended with `provider.internal` and “the engine is starting (a minute or two); try again shortly”. The client logged `Failed to drain Session` and recorded the session as idle/failed. |
| 20:59:33.880 | The one-pass worker became ready **19.46 s after the failure**. The first call it served read 89,870 tokens cold and generated 652. |
| 21:01:02.016 / .053 | Strata finished that call. Discord A recorded Quick Normal turn 9489 with exactly **89,870 input, zero cache read and 652 output**. Its next turn reused 90,521 tokens and generated 547, also matching the engine. |
| 21:07:36 / 21:31:50 | A new user message arrived in OpenCode. The review resumed and eventually reached idle/succeeded. It had stayed failed when the one-pass worker became ready. |

This ties the one-pass worker to a specific Discord turn, and the terminal error to a specific OpenCode continuation. The picker’s chat route checks the worker’s context size during request preparation. It can return the recorded error while the new worker is starting, before the queued inference path can wait for readiness. The logs do not explain the entire interval between the successful shell command and the recorded failure. [Chat request preparation](https://github.com/LeoStehlik/Strata/blob/b2df5fb0cf0b20b84c321f095ec49a257db209d9/terminal/serve/server.py#L8509-L8515) · [Startup guard](https://github.com/LeoStehlik/Strata/blob/b2df5fb0cf0b20b84c321f095ec49a257db209d9/terminal/serve/server.py#L5866-L5875)

## 2. Four worker reloads while clients alternated

Each row is the **first completed model call after that reload**. All four had zero prompt reuse. OpenClaw and OpenCode independently recorded the indicated token counts and tool calls.

| Switch → ready (UTC) | Load | Client / turn | Prompt → generated | Completed tool action (UTC) |
| --- | ---: | --- | ---: | --- |
| 21:32:09.821 → 21:33:50.833 | 101.0 s | Discord B, 22810 · one pass | 118,905 → 941 | `dispatch_action` result recorded at 21:35:51.936 |
| 21:35:49.486 → 21:37:54.690 | 125.2 s | OpenCode review helper, 243 · two passes | 64,020 → 165 | Source read and Git diff completed by 21:39:17.247 |
| 21:39:18.648 → 21:41:35.752 | 137.1 s | Discord B, 22814 · one pass | 121,827 → 1,600 | `write` result recorded at 21:43:52.213 |
| 21:43:53.320 → 21:46:17.294 | 144.0 s | OpenCode parent, 6134 · two passes | 103,425 → 365 | WrenLore `get_context` and local tool discovery completed at 21:48:35.117 |

### Where the 8m11s went on the WrenLore request

| Interval | Elapsed | Evidence |
| --- | ---: | --- |
| 21:40:24.028 → 21:43:53.320 | 209.29 s | From user message to start of the two-pass reload. During this interval the worker finished loading and serving Discord B. OpenCode created its assistant record at 21:41:41.365. There is no per-request queue timestamp here to assign all 209 s to the FIFO. |
| 21:43:53.320 → 21:46:17.294 | 143.97 s | Two-pass worker reload, from the service journal. |
| 21:46:17.294 → 21:48:35.017 | 137.72 s | Strata measured 125.557 s of prefill and 12.146 s generating 365 tokens. OpenCode recorded its first token at 21:48:22.980. |
| 21:48:35.044 → 21:48:35.117 | 0.073 s | Kobe's `execute` wrapper ran `get_context` and searched the local tool catalog. It returned the identity and tool list. This measures the whole wrapper, including the MCP operation. |

From the user message to the tool result was **491.089 s**. The same two-pass worker then handled the helper's 68,536-token request, taking 83.193 s for prefill. The parent's next step was recorded as interrupted at 21:50:04.890. That later interruption has a different recorded outcome from the engine-starting failure in incident 1.

## 3. A tool turn after rollback

The original non-loop service reported ready at **22:09:08.180**. Later, the same OpenCode parent received a user message at **22:21:04.621**. Turn 6357 reused **136,443 of 136,471** prompt tokens. Prefill took **340 ms** and the first token reached OpenCode at **22:21:05.336**, **715 ms** after the user message. The model generated 1,061 tokens. The WrenLore `create_page` wrapper ran from **22:21:23.343 to 22:21:23.450** (**107 ms**) and returned a page ID and URL. The follow-up reached idle/succeeded at **22:21:29.100**.

This warm-cache turn completed its tool action in **18.8 s** from the user message and continued successfully. The two examples differ in prompt, tool, output length and cache state. A speedup factor would require a controlled comparison.

## December 3 coding trial

Give Kobe OpenCode exclusive use of Tiercel for a coding session. Route Discord elsewhere for that window and verify that the engine keeps one pass count throughout each run. Today’s timestamps measure the cost of switching a shared worker. The question for the isolated session is whether a second pass improves completed coding work enough to justify its latency.

- Use the **same loop-capable binary** for the one-pass and two-pass arms. Select each mode and wait until the worker is ready before timing it. Keep the model, quant, thinking setting, drafter and tool permissions fixed. Record startup time separately.
- Give each arm the same coding task and acceptance tests in a fresh checkout of the same commit, with a new OpenCode conversation and an equally cold prompt cache. Keep helper concurrency consistent. Preserve the resulting patches separately so the second arm starts without the first arm’s answer.
- Compare time to first useful tool action, total task time, tests passed and reviewer corrections. Alongside those outcomes, capture tokens read/reused/generated, tool timings, retries and pass switches. A single paired task gives a case study. Repeat across tasks before treating the result as a general coding advantage.

## How the records were matched

- **Tiercel.** The systemd user journal for `strata-flash-next` supplies switch, readiness and generation-completion times. The engine log supplies the worker executable, pass arguments, prompt size, tokens reused/read, emitted tokens, prefill and decode milliseconds.
- **Kobe.** OpenCode's `session_message` records supply user submission, first token, assistant outcome, tool name and `time.ran` / `time.completed`. The client error was also recorded in `opencode.log` at 20:59:14.423. For matching, generated tokens equal OpenCode's output plus reasoning.
- **Mac mini.** OpenClaw's Discord agent database supplies the Quick Normal model ID, token counts, assistant timestamps and tool results. The two Discord B results were matched to their calls by tool-call ID. The CSV uses the transcript record time for the result.
- **Cross-check.** Each of the 12 exported model calls matches on total prompt tokens, reused tokens, tokens read and generated tokens. The journal completion time was cross-checked against the client's recorded completion. The systems use separate clocks, so millisecond ordering across hosts is approximate. No common end-to-end request ID was required. The exports omit message contents, tool arguments, account IDs, channel IDs and credentials.
