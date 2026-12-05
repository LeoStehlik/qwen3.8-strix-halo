# Two-pass Flash-Next on Strix Halo

**The original non-loop engine is back in production.** The picker release and reproduction instructions below describe the December 2 trial. [Rollback findings and priorities](production-2026-12-02.md#why-the-picker-was-withdrawn)

This experiment runs the Looped adapter against the same Unsloth UD-Q4_K_XL base and DFlash2 drafter as Tiercel's production service. T1 uses the ordinary model. T2 sends the activations through layers 16–31 a second time and uses the learned adapter. The base weights are shared. Each pass has its own recurrent and attention state.

## What changed in the Skeptikal Techie (Leo) build

| Component | Change on Tiercel |
| --- | --- |
| Strata v0.2.23 cache baseline, `eee57f1` | Carried upstream PR #7382 so new conversations can park when pinned entries fill the cache. PR #7346 adds direct spill to SSD when RAM cannot take a conversation. The shared service enables it with `STRATA_SPILL_STREAM=1`. |
| HIP loop engine, `6f09a62` | Ported Alexey Fateev’s recurrent adapter path to the Radeon 8060S. FP32 matrix multiplication uses hipBLAS. The loader reads the adapter’s nested configuration. Two passes run core layers 16–31 twice using the same base weights. |
| Saved conversations | The adapter contents, pass count and LoopCD weight contribute to checkpoint identity. A fresh process restored its own mode’s continuation, and cross-mode restoration was rejected. |
| Optional Control picker, `b2df5fb` | Quick Fast = one pass, thinking off. Quick Normal = one pass, xhigh. Coding = two passes, xhigh. Experimental = three passes, xhigh. The Quick modes share a worker. Changing pass count reloads it and uses a separate spill directory. |

The fork supplies the engine and optional picker. Fateev supplies the trained adapter and matching JSON. The December 5 check found the cache-patched single-pass engine serving shared traffic. The isolated coding trial used the two-pass binary with UD-Q4_K_XL and DFlash2. Four reloads in the earlier mixed-client trial took 101–144 seconds each. [Skeptikal Techie fork](https://github.com/LeoStehlik/Strata#what-i-adapted) · [Pinned adapter files](https://huggingface.co/alesha-pro/Looped-Qwen3.8-Flash-Next/tree/6dd1db3e9e66ae80e29cfc816f604cc0960e0cec) · [Mixed-client measurements](interleaved-clients-2026-12-02.md) · [Coding comparison](https://github.com/LeoStehlik/qwen4-vs-qwen3.8-flash-next-coding-bakeoff)

## Results on December 2, 2026

One AMD Ryzen AI Max+ 395 with Radeon 8060S (gfx1151), 128 GB unified memory, Ubuntu 26.04.1, kernel 7.0.0-44-generic, CPU governor `performance`. All 24,576 experts were resident. Both variants used one slot, INT8 KV, an 8,192-token context, 2,048-token prefill chunks, DFlash2 window 8, draft confidence 0.35, greedy sampling, and thinking off. The timed prompt followed the same retrieval and tool probes in each fresh process. The model was loaded, and the timed prompt had zero reused tokens. One run per variant.

| 4,860 input tokens, 128 generated | One pass | Two passes |
| --- | ---: | ---: |
| Prefill | 996 tok/s (4.88 s) | 656 tok/s (7.41 s) |
| Generation | 42.3 tok/s (3.02 s) | 30.6 tok/s (4.19 s) |
| Engine request wall time | 7.90 s | 11.60 s |
| Draft tokens accepted / offered | 73 / 146 | 76 / 154 |

On this prompt the loop took 3.69 seconds longer. Both variants passed the retrieval and tool cases. Coding uses two passes to evaluate the quality tradeoff. This single fixture does not establish a coding or reasoning advantage.

| Check | Observed result |
| --- | --- |
| Candidate with adapter omitted vs prior production binary | Exact output token IDs on retrieval. Both saved 138,473,060 bytes. |
| Two-pass activation | Engine reported T=2, core layers 16–31, 8 coda layers and 210 hooks. |
| In-process and fresh-process restore | Both variants reused 1,435 tokens and reproduced their own exact continuations. Two-pass saved 184,505,844 bytes, 33% larger. Both returned `copper-orchid`; two-pass added a leading space. |
| Cross-variant state | Each mode rejected the other's saved state with `model fingerprint differs`. |
| Tool and continuation | Both emitted exactly `lookup_bin({"bin_id":407})` through Strata's parser and reported `BIRCH-7031` from the simulated tool result. |
| Native engine tests | Both `conversation_cache_test` and `conversation_spill_test` passed. |

[Full synthetic probe receipts](receipts.json) include timing, token IDs, draft counts and restore replies. The first, discarded control appended a space after the model's completed chat template and produced only an end token on the production binary. The published fixture checkpoints before the question and leaves the rendered chat prompt intact.

Immediately after the comparison the normal service restarted with its original executable (SHA-256 `787516f2948854f67cba5efc5c08fefb6390383976ca6f877063d13ec971619f`), its 262,144-token context and DFlash2. Authenticated health and a real chat completion passed. The published binary was downloaded from the release and matched the tested executable (SHA-256 `569f565783ccec27a0c6fa31a5b911c2b6f70f91a852ce3cf8e5ded9b164b398`).

## Production rollout

The enabled `strata-flash-next.service` serves all four presets at the existing Tiercel provider URL. On a restart it loads Coding (two passes). Its private Control 0.1.70 copy dispatches requests by model ID. The service uses INT8 KV, DFlash2, a 262,144-token context and 16,384-token prefill chunks in all modes.

| OpenClaw and OpenCode picker | API model ID | Passes | Thinking |
| --- | --- | ---: | --- |
| Quick Fast | `qwen3.8-flash-next-quick-fast` | 1 | Off |
| Quick Normal | `qwen3.8-flash-next-quick-normal` | 1 | xhigh |
| Coding | `qwen3.8-flash-next-unsloth-ud-q4_k_xl` | 2 | xhigh |
| Experimental | `qwen3.8-flash-next-3p` | 3 | xhigh |

During the trial, Discord defaulted to **Quick Normal**. Kobe OpenCode and the server's canonical model ID defaulted to **Coding**. The one-pass Discord trace shows a full 85.6K read followed by two tool continuations with more than 99.8% prefix reuse. [Live measurements, compaction breakdown and next steps](production-2026-12-02.md)

Select the **tiercelmoe** provider in OpenClaw’s `/model` picker, or **tiercel** in OpenCode’s model picker. For OpenCode CLI, use `opencode run --model tiercel/<API model ID>`. Each client or conversation selects its own preset. Tiercel runs one engine at a time. When the next request needs a different pass count, the server waits for the current turn, unloads its process and loads the requested mode. The in-memory conversation cache starts cold. Quick Fast and Quick Normal can alternate on the same loaded process. Each distinct pass count has its own SSD spill directory. The explicit reasoning preset also applies when a client sends a contrary thinking flag.

**Reproduce the picker.** Start from the [combined release](https://github.com/LeoStehlik/Strata/releases/tag/tiercel-loop-picker-v1). Install the tested engine with its matching HIP-Halo libraries. Make a separate copy of Control 0.1.70 and overlay both `terminal/serve/server.py` and `terminal/serve/loop_modes.py` into that copy's `serve/` directory. Add the [four-entry profile object](https://github.com/LeoStehlik/Strata/blob/b2df5fb0cf0b20b84c321f095ec49a257db209d9/docs/LOOPED_ADAPTER.md#select-a-pass-count-by-api-model-id-on-tiercel) to the serving profile. Point its `exe` at the loop engine and `lib_dirs` at the matching runtime. Its `user_args` must select the adapter, `--loop-passes 2` and a dedicated `--conversation-spill-dir`. Start that Control copy's `strata.py serve --profile …` with its packaged Python. Register the four IDs in the client. On OpenClaw, extend the provider catalog, model defaults/aliases, and each applicable agent's model-policy allowlist. On OpenCode, add all four under the existing provider's models.

**Live verification.** The Mac mini authenticated using Francis's OpenClaw provider credentials. A 19,981-token two-pass request invoked `lookup_bin` with integer `407`. The follow-up reused 20,010 tokens and returned the tool's receipt code. The running OpenClaw Gateway reported all four picks available to Francis and discord-local. Kobe's OpenCode model list reported all four. The server unit suite, including the preset regressions, passed 464 tests.

A streaming test exercised Fast → Normal → Experimental → Coding with the same arithmetic prompt. All four returned 43. The host process arguments and authenticated health confirmed 1, 1, 3 and 2 passes. The two quick presets used the same PID. Fast emitted zero reasoning characters even with contrary client settings, and each xhigh preset emitted a reasoning stream. Requests that changed pass count took **79.8, 94.4 and 115.9 seconds** including loading, prompt processing and the answer. Switching between Quick presets took **1.4 seconds** including the answer. These are single requests while validating the deployment. OpenCode also returned the expected answer using its Coding picker entry from Kobe; its first CLI run reported a retry during changeover. [Per-request measurements](picker-verification.json)

**Rollback on Tiercel.** The private profile directory is `~/.local/share/strata/flash-next`. To go back to the original single-pass service, remove the `40-loop-picker.conf` systemd user override, restore `strata-known-good.json` from its `deployment-single-before-loop-20261202` subdirectory, run `systemctl --user daemon-reload` and restart the unit. This restores the original executable, arguments and spill path. If credentials have since rotated, carry the current credentials forward. Select the canonical ID in clients when using the old server.

## Source and artifacts

- [Tiercel engine source](https://github.com/LeoStehlik/Strata/tree/tiercel/flash-next-loop-hip) and [gfx1151 binary release](https://github.com/LeoStehlik/Strata/releases/tag/tiercel-loop-gfx1151-v1).
- [Strata v0.2.23](https://github.com/Niko1221/Strata/releases/tag/v0.2.23), plus [pinned conversation eviction, PR 7382](https://github.com/Niko1221/Strata/pull/7382) and [direct SSD spill, PR 7346](https://github.com/Niko1221/Strata/pull/7346). The combined cache baseline is `eee57f1` in the Tiercel branch.
- [Alexey Fateev's Strata fork](https://github.com/alesha-pro/Strata) supplied four commits, `a264c20`, `0ae912b`, `3c6d9b6` and `110d2e4`. The Tiercel port maps FP32 GEMM to hipBLAS, reads the released adapter's nested configuration, and binds saved state to the adapter contents, pass count and LoopCD weight.
- [Adapter and matching JSON sidecar](https://huggingface.co/alesha-pro/Looped-Qwen3.8-Flash-Next/tree/6dd1db3e9e66ae80e29cfc816f604cc0960e0cec). Download both files into the same directory. Check `ckpt_final.safetensors` against SHA-256 `021b46c882468bd623b81a887ebd3ed2dcbc4c3a00a53e1ebb3b7c1d21230602` and `ckpt_final.json` against `18abd13b055cfa771783d9141380b9f27cd800b1da2613f620a1fd86eacaf8b7`.
- [Unsloth base shards](https://huggingface.co/unsloth/Qwen3.8-Flash-Next-GGUF/tree/38bb39ee97821de2c9009abb7e93950eec396e66/UD-Q4_K_XL). File sizes and SHA-256 digests are recorded in [base-shards.json](base-shards.json). Use the matching generated Strata pack, tokenizer and DFlash2 pack. The tested drafter SHA-256 is `4df2e5ab2b47c064afbe662e16e4f06569877125c2d0e2123a4ac755266c664c`. See the [Flash-Next deployment guide](../../docs/STRATA-FLASH-NEXT.md).

## Run the binary

Extract the [Linux HIP Halo runtime](https://github.com/Niko1221/Strata/releases/download/v0.2.22/strata-engine-0.1.69-linux-x86_64-hip-halo.tar.gz) into a new directory. Its archive SHA-256 is `06209bb6b79d236624d8ae1fb08dbcccd555bf97521a59ca69534addf086e037`. This is the Qwen HIP runtime selected by the v0.2.23 release feed. The engine source is v0.2.23. Keep the libraries and tuning tables together. Copy the executable from the Tiercel release into this private copy in place of its original executable.

Set `LD_LIBRARY_PATH` to include the directory containing the copied executable and libraries. Use the same target, drafter and tokenizer arguments as a working single-GPU Flash-Next deployment. For T1 omit all loop options. For T2 append the following arguments:

```sh
--loop-adapter /path/to/ckpt_final.safetensors --loop-passes 2
```

Select a separate conversation-spill directory for each variant if persistent spill is enabled. Upstream removes other model fingerprints under the same spill root on startup. The trial below uses explicit private SAVE/RESTORE files and disables the automatic tiers.

## Build from source

On a Linux gfx1151 build host with CMake, Ninja, a host C++ compiler, and the ROCm HIP SDK, set `ROCM_PATH` to the SDK root. This run used ROCm 7.14.1, GCC 15.2 and CMake 4.2.3. Run these commands in the engine repository at the release tag:

```sh
export HIP_PATH="$ROCM_PATH"
export PATH="$ROCM_PATH/bin:$PATH"
export LD_LIBRARY_PATH="$ROCM_PATH/lib:$ROCM_PATH/lib/rocm_sysdeps/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
cmake -S engine -B build-tiercel-loop -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_ENABLE_HIP=ON -DSTRATA_BUILD_TESTS=OFF \
  -DSTRATA_BUILD_CONVERSATION_TESTS=ON -DSTRATA_AMD_COMMUNITY_TUNING=ON \
  -DCMAKE_HIP_ARCHITECTURES=gfx1151 -DCMAKE_PREFIX_PATH="$ROCM_PATH" \
  -DCMAKE_HIP_COMPILER="$ROCM_PATH/lib/llvm/bin/clang++" \
  -DCMAKE_HIP_COMPILER_ROCM_ROOT="$ROCM_PATH" -DCMAKE_HIP_FLAGS="--rocm-path=$ROCM_PATH"
cmake --build build-tiercel-loop --target strata conversation_cache_test conversation_spill_test -j5
ctest --test-dir build-tiercel-loop -R '^(conversation_cache|conversation_spill)(_test)?$' --output-on-failure
```

## Reproduce the comparison

Use one full-model process at a time on the 128 GB host. The fixture uses the engine protocol and Strata's chat template and tokenizer. The cache baseline and the candidate use the same launch settings in [launch.example.json](launch.example.json). Set `STRATA_PACK`, `STRATA_NATIVE` (first GGUF shard), `STRATA_PROFILE` (private copy of the ranked expert profile), `STRATA_DFLASH_PACK` and `STRATA_DRAFT_VOCAB` to file or directory paths. Set `SOURCE` to the Tiercel engine checkout, `BASELINE` to the known-good patched binary, `ENGINE` to the candidate, `ADAPTER` to the safetensors, and `PYTHON` to the Strata control Python with its tokenizer/template dependencies. Switch `LD_LIBRARY_PATH` to the matching runtime directory for the probes.

```bash
out=$(mktemp -d)
args=(--source "$SOURCE" --launch launch.example.json --out "$out")
"$PYTHON" check.py "${args[@]}" --engine "$BASELINE" --label production
"$PYTHON" check.py "${args[@]}" --engine "$ENGINE" --label single
"$PYTHON" check.py "${args[@]}" --engine "$ENGINE" --adapter "$ADAPTER" --label loop --reject "$out/single.session"
"$PYTHON" check.py "${args[@]}" --engine "$ENGINE" --adapter "$ADAPTER" --label loop_fresh --restore "$out/loop.session"
"$PYTHON" check.py "${args[@]}" --engine "$ENGINE" --label single_cross --restore "$out/single.session" --reject "$out/loop.session"
```

The test saves a partial prompt, consumes the remaining question and compares greedy output before and after restoring the prefix. A new process repeats the read. The two fresh processes also measure a synthetic warehouse-writing task and parse a typed tool call followed by a synthetic receipt. Their JSON records include actual token counts, prompt and decode times, and draft acceptance. No external tools are executed.
