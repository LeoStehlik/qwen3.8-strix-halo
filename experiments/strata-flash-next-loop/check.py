"""Probe one private engine over its stdin/stdout protocol. Each invocation loads the full model."""
import argparse
import json
import os
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Strata checkout")
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--launch", type=Path, required=True, help="JSON with args, env and tokenizer")
    parser.add_argument("--adapter", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--reject", type=Path, help="checkpoint from a different inference configuration")
    parser.add_argument("--restore", type=Path, help="same-configuration checkpoint from an earlier process")
    args = parser.parse_args()
    terminal = args.source.resolve() / "terminal"
    sys.path[:0] = [str(terminal / "tools" / "qwen35"), str(terminal / "tools"), str(terminal)]
    from q36_harness import Eng
    from conversation_cache_parity import load_tokenizer
    from serve.frontend import ChatTemplate, OutputParser

    launch = json.loads(args.launch.read_text())
    tok_dir = Path(os.path.expandvars(launch["tokenizer"]))
    tok = load_tokenizer(tok_dir)
    template = ChatTemplate(tok_dir / "chat_template.jinja")
    options = [os.path.expandvars(item) for item in launch["args"]]
    if args.adapter:
        options += ["--loop-adapter", str(args.adapter), "--loop-passes", "2"]
    args.out.mkdir(parents=True, exist_ok=True)
    prefix = args.out / args.label
    if prefix.with_suffix(".json").exists():
        parser.error("Choose a fresh output label.")
    session = prefix.with_suffix(".session").resolve()
    doc = "The internal label for the December delivery is copper-orchid.\n"
    doc += "\n".join(f"Item {i}: check the inventory and sign the receiving slip." for i in range(96))
    user = doc + "\nWhat is the internal label? Reply with only the label."
    ids = tok.encode(template.render([{"role": "user", "content": user}], enable_thinking=False), parse_special=True)

    checkpoint_ids = ids[:-32]

    def state(command, wanted):
        engine.send(command)
        while True:
            line = engine.line(120)
            if line is None:
                raise RuntimeError("engine ended during " + command.split()[0])
            if line.startswith(("SAVED ", "RESTORED ", "SERR ")):
                if not line.startswith(wanted):
                    raise RuntimeError(line)
                return line

    stderr = prefix.with_suffix(".log")
    engine = Eng(str(args.engine), options, env=launch["env"], log=stderr)
    try:
        def generate(tokens, limit, keys=""):
            result, done, _, wall = engine.solo(tokens, limit, "temperature=0 " + keys)
            fields = done.split()
            return dict(ids=result, text=tok.decode(result), done=done, wall_s=round(wall, 4),
                        prompt_tokens=int(fields[2]), prompt_ms=float(fields[3]),
                        decode_ms=float(fields[4]), reused_tokens=int(fields[8]))

        record = {"label": args.label, "ready": engine.ready, "load_s": round(engine.load_s, 3)}
        if args.reject:
            refused = state("RESTORE " + str(args.reject.resolve()), "SERR ")
            if not any(w in refused.lower() for w in ("fingerprint", "identity", "different model", "model files", "config mismatch", "another model")):
                raise RuntimeError("expected an identity refusal, got " + refused)
            record["cross_restore"] = refused
        # A second GEN on the same prefix can resume exactly at a saved boundary.
        # Prompt-only completion lets both branches consume the same next token.
        if args.restore:
            record["fresh_restore"] = state("RESTORE " + str(args.restore.resolve()), "RESTORED ")
        else:
            record["prefill"] = generate(checkpoint_ids, 0, "prefill=1")
            record["save"] = state("SAVE " + str(session), "SAVED ")
        direct = generate(ids, 24)
        record["answer"] = direct
        if not args.restore:
            other = tok.encode(template.render([{"role": "user", "content": "Spell the word emerald."}], enable_thinking=False), parse_special=True)
            generate(other, 7)
            record["restore"] = state("RESTORE " + str(session), "RESTORED ")
            restored = generate(ids, 24)
            record["restored_answer"] = restored
            assert restored["ids"] == direct["ids"] and direct["ids"], (direct, restored)
            assert min(direct["reused_tokens"], restored["reused_tokens"]) >= len(checkpoint_ids) - 1
        assert "copper" in direct["text"].lower() and "orchid" in direct["text"].lower(), direct
        if args.restore:
            previous = json.loads(args.restore.with_suffix(".json").read_text())
            if direct["ids"] != previous["answer"]["ids"] or direct["reused_tokens"] < len(checkpoint_ids) - 1:
                raise RuntimeError("fresh-process continuation differs from the original checkpoint")
            # Exercise the frontend's native-call parser using synthetic inventory.
            def chat(messages, tools, limit):
                rendered = template.render(messages, tools=tools, enable_thinking=False)
                return generate(tok.encode(rendered, parse_special=True), limit)

            tools = [{"name": "lookup_bin", "description": "Look up a warehouse bin.",
                      "parameters": {"type": "object", "properties": {"bin_id": {"type": "integer"}},
                                     "required": ["bin_id"]}}]
            messages = [{"role": "user", "content": "Use lookup_bin to check bin 407. Tell me the receipt code returned."}]
            call = chat(messages, tools, 112)
            output = OutputParser(thinking=False, tools=tools, declared_only=True)
            events = output.feed(call["text"].removesuffix("<|im_end|>")) + output.finish()
            calls = [{"name": e.call.name, "arguments": e.call.arguments} for e in events if e.kind == "tool_call"]
            record["tool"] = {"generation": call, "calls": calls,
                              "exact": calls == [{"name": "lookup_bin", "arguments": {"bin_id": 407}}]}
            if record["tool"]["exact"]:
                messages += [{"role": "assistant", "content": "", "tool_calls": [{"function": calls[0]}]},
                             {"role": "tool", "content": '{"receipt_code":"BIRCH-7031"}'}]
                reply = chat(messages, tools, 80)
                record["tool"]["continuation"] = reply
                record["tool"]["receipt_correct"] = "BIRCH-7031" in reply["text"]
            # Same 128-token output budget for each engine; cold prefix, already loaded weights.
            ledger = "\n".join(f"Warehouse event {i}: scanned, recorded, and cleared by the shift supervisor."
                               for i in range(260))
            question = ledger + "\nWrite a detailed 300-word training guide for the next shift using these records."
            record["timed_generation"] = chat([{"role": "user", "content": question}], None, 128)
        prefix.with_suffix(".json").write_text(json.dumps(record, indent=2) + "\n")
        print(args.label, direct["text"], "tokens", len(direct["ids"]), "reused", direct["reused_tokens"], flush=True)
    finally:
        engine.close()


if __name__ == "__main__":
    main()
