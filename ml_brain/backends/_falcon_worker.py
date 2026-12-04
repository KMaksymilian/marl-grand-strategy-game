"""Private JSONL worker. Model imports and allocations stay in this process."""

from contextlib import redirect_stdout
import json
import os
import sys
from time import monotonic

from .falcon import FALCON_MODEL, FALCON_REVISION


def _peak_rss_bytes() -> int:
    """Report the worker's peak resident memory in bytes across supported platforms."""
    if os.name == "nt":
        import psutil

        return psutil.Process().memory_info().peak_wset

    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def _generate_replies(device: str, dtype: str, max_new_tokens: int, local_files_only: bool):
    """Load Falcon once and yield greedy completions with token counts, elapsed seconds, and peak memory."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    source = {
        "revision": FALCON_REVISION, "local_files_only": local_files_only, "trust_remote_code": False,
    }
    tokenizer = AutoTokenizer.from_pretrained(FALCON_MODEL, **source)
    model = AutoModelForCausalLM.from_pretrained(
        FALCON_MODEL, dtype=getattr(torch, dtype), use_safetensors=True, **source,
    ).to(device).eval()

    for line in sys.stdin.buffer:
        request = json.loads(line.decode("utf-8"))
        prompt = request["prompt"]
        started = monotonic()
        if device == "cuda":
            torch.cuda.reset_peak_memory_stats()
        if tokenizer.chat_template:
            inputs = tokenizer.apply_chat_template(
                [{"role": "user", "content": prompt}], add_generation_prompt=True,
                return_tensors="pt", return_dict=True,
            ).to(device)
        else:
            inputs = tokenizer(prompt, return_tensors="pt").to(device)
        with torch.inference_mode():
            sequences = model.generate(
                **inputs, do_sample=False, max_new_tokens=max_new_tokens,
                pad_token_id=tokenizer.eos_token_id,
            )
        input_tokens = inputs["input_ids"].shape[-1]
        completion = sequences[0, input_tokens:]
        text = tokenizer.decode(completion, skip_special_tokens=True).strip()
        yield {
            "status": "ok", "text": text, "input_tokens": input_tokens,
            "output_tokens": completion.numel(), "inference_s": monotonic() - started,
            "peak_rss_bytes": _peak_rss_bytes(),
            "peak_cuda_reserved_bytes": torch.cuda.max_memory_reserved() if device == "cuda" else None,
        }


def main() -> None:
    """Read generation requests from stdin and reserve stdout for JSON replies."""
    device, dtype, token_limit, mode = sys.argv[1:]
    protocol = sys.stdout.buffer

    def send(record: dict) -> None:
        """Write and flush one UTF-8 JSON record so the parent can read it immediately."""
        protocol.write((json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
        protocol.flush()

    # Reserve stdout for the transport even if model dependencies print progress.
    with redirect_stdout(sys.stderr):
        try:
            for record in _generate_replies(device, dtype, int(token_limit), mode == "local"):
                send(record)
        except BrokenPipeError:
            return
        except Exception:
            send({"status": "error"})


if __name__ == "__main__":
    main()
