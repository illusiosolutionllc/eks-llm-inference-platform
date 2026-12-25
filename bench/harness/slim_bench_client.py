#!/usr/bin/env python3
"""Slim, zero-dependency Python 3.12 async serving benchmark client for vLLM.

Designed to run off the GPU node inside digest-pinned `python:3.12-slim` on small
`system` nodes (e.g. `t3.medium`, 30 GiB EBS) with zero CUDA/PyTorch footprint.

Implements the exact `bench/METHOD.md` serving benchmark protocol against vLLM's
OpenAI-compatible `/v1/completions` SSE endpoint:
- Pre-tokenized integer prompt IDs (`prompt: list[int]`) discovered via vLLM's
  `/tokenize` endpoint (exact token lengths with zero client-side tokenizer bloat)
- Workloads: `random` (unique prompts) and `prefix_repetition` (shared prefix +
  unique suffixes)
- Load modes: closed-loop (`--max-concurrency`), open-loop Poisson
  (`--request-rate` + `--burstiness`), and open-loop ramp-up
  (`--ramp-up-strategy linear|exponential`)
- Warmups (`--num-warmups`) executed before the measurement clock starts, each
  carrying a unique `cache_salt` so warmups neither pollute results nor pre-prime
  the prefix cache
- Exact `--goodput` evaluation, `--ignore-eos`, `--seed`, and linear-interpolated
  p50/p95/p99 latency stats for TTFT, TPOT, ITL, and E2EL matching `vllm bench serve`
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import math
import random
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

PROTOCOL_VERSION = "0.35.0"

_SEED_VOCAB_TEXT = (
    "kubernetes autoscaling inference latency throughput cluster container scheduler "
    "memory compute network storage workload metric request response stream token "
    "prefix cache batch queue timeout retry budget margin cost price model server "
    "client benchmark median percentile saturation utilization capacity region zone "
    "engine kernel tensor matrix vector attention layer weight checkpoint prompt "
    "output input context window sequence decode prefill warmup profile telemetry "
    "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron "
    "pi rho sigma tau upsilon phi chi psi omega zero one two three four five six seven "
    "eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
    "nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand "
    "north south east west red blue green yellow orange purple silver gold copper iron "
    "quartz granite basalt cedar pine maple birch oak river valley summit ridge harbor "
    "signal packet router switch gateway proxy ledger audit policy schema version hash"
)


@dataclass
class RequestResult:
    ok: bool
    input_tokens: int
    output_tokens: int
    ttft_s: float | None
    e2el_s: float | None
    tpot_s: float | None
    itls_s: list[float]
    finish_time_s: float | None
    error: str | None = None


def percentile_linear(values: list[float], pct: float) -> float:
    """Linear-interpolated percentile matching numpy.percentile default."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return float(ordered[lo])
    frac = rank - lo
    return float(ordered[lo] + frac * (ordered[hi] - ordered[lo]))


def summarize_ms(values_s: list[float]) -> dict[str, float]:
    ms = [v * 1000.0 for v in values_s]
    if not ms:
        return {"mean": 0.0, "median": 0.0, "std": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0}
    med = percentile_linear(ms, 50.0)
    return {
        "mean": float(statistics.fmean(ms)),
        "median": med,
        "std": float(statistics.pstdev(ms)) if len(ms) > 1 else 0.0,
        "p50": med,
        "p95": percentile_linear(ms, 95.0),
        "p99": percentile_linear(ms, 99.0),
    }


def parse_goodput(items: list[str] | None) -> dict[str, float]:
    targets: dict[str, float] = {}
    for raw in items or []:
        if ":" not in raw:
            raise ValueError(f"Invalid --goodput item {raw!r}; expected metric:ms (e.g. ttft:500)")
        metric, val_str = raw.split(":", 1)
        metric = metric.strip().lower()
        if metric not in {"ttft", "tpot", "e2el"}:
            raise ValueError(f"Unsupported --goodput metric {metric!r}; expected ttft, tpot, or e2el")
        val = float(val_str)
        if val <= 0:
            raise ValueError(f"--goodput threshold for {metric} must be > 0, got {val}")
        targets[metric] = val
    return targets


async def _read_http_headers(reader: asyncio.StreamReader) -> tuple[int, dict[str, str]]:
    status_line = await reader.readline()
    if not status_line:
        raise RuntimeError("Empty HTTP response (connection closed before status line)")
    parts = status_line.decode("latin-1").strip().split(" ", 2)
    if len(parts) < 2 or not parts[1].isdigit():
        raise RuntimeError(f"Malformed HTTP status line: {status_line!r}")
    status_code = int(parts[1])
    headers: dict[str, str] = {}
    while True:
        line = await reader.readline()
        if not line or line in (b"\r\n", b"\n"):
            break
        decoded = line.decode("latin-1").strip()
        if ":" in decoded:
            k, v = decoded.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status_code, headers


async def _iter_http_body_lines(reader: asyncio.StreamReader, headers: dict[str, str]):
    """Yield decoded lines from either chunked or non-chunked HTTP/1.1 response body."""
    te = headers.get("transfer-encoding", "").lower()
    if "chunked" in te:
        buf = b""
        while True:
            size_line = await reader.readline()
            if not size_line:
                break
            size_hex = size_line.split(b";", 1)[0].strip()
            if not size_hex:
                continue
            chunk_len = int(size_hex, 16)
            if chunk_len == 0:
                # Consume trailing CRLF/trailers
                while True:
                    trailer = await reader.readline()
                    if not trailer or trailer in (b"\r\n", b"\n"):
                        break
                break
            chunk = await reader.readexactly(chunk_len)
            # Consume trailing CRLF after chunk data
            await reader.readline()
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                yield line.decode("utf-8", errors="replace").rstrip("\r")
        if buf:
            yield buf.decode("utf-8", errors="replace").rstrip("\r")
    else:
        cl_str = headers.get("content-length")
        if cl_str is not None and cl_str.isdigit():
            raw = await reader.readexactly(int(cl_str))
            for line in raw.decode("utf-8", errors="replace").splitlines():
                yield line
        else:
            while True:
                line = await reader.readline()
                if not line:
                    break
                yield line.decode("utf-8", errors="replace").rstrip("\r\n")


async def http_post_json(base_url: str, path: str, payload: dict[str, Any], timeout_s: float = 30.0) -> tuple[int, str]:
    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    use_ssl = parsed.scheme == "https"
    body = json.dumps(payload).encode("utf-8")
    req = (
        f"POST {path} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii") + body

    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(host, port, ssl=use_ssl),
        timeout=timeout_s,
    )
    try:
        writer.write(req)
        await asyncio.wait_for(writer.drain(), timeout=timeout_s)
        status, headers = await asyncio.wait_for(_read_http_headers(reader), timeout=timeout_s)
        lines: list[str] = []
        async for line in _iter_http_body_lines(reader, headers):
            lines.append(line)
        return status, "\n".join(lines)
    finally:
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


async def discover_vocab_token_ids(base_url: str, model_id: str) -> list[int]:
    """Query vLLM's /tokenize endpoint once to obtain valid non-special vocab IDs."""
    with contextlib.suppress(OSError, TimeoutError, ValueError, RuntimeError):
        status, body = await http_post_json(
            base_url,
            "/tokenize",
            {"model": model_id, "prompt": _SEED_VOCAB_TEXT, "add_special_tokens": False},
            timeout_s=20.0,
        )
        if status == 200:
            data = json.loads(body)
            tokens = [int(t) for t in (data.get("tokens") or []) if isinstance(t, int) and t > 0]
            unique_tokens = sorted(set(tokens))
            if len(unique_tokens) >= 64:
                return unique_tokens
    # Safe deterministic fallback token IDs (valid non-special BPE range for Qwen2.5/Llama3/Mistral)
    return list(range(1000, 12000))


def build_prompt_dataset(
    *,
    dataset_name: str,
    vocab_ids: list[int],
    num_prompts: int,
    seed: int,
    random_input_len: int,
    random_output_len: int,
    random_prefix_len: int,
    prefix_len: int,
    suffix_len: int,
    num_prefixes: int,
    prefix_output_len: int,
) -> list[tuple[list[int], int]]:
    """Build deterministic (prompt_token_ids, output_len) pairs matching vLLM v0.35.0 datasets."""
    rng = random.Random(seed)
    n_vocab = len(vocab_ids)
    if n_vocab < 2:
        raise ValueError("Vocabulary pool must contain at least 2 distinct token IDs")

    dataset: list[tuple[list[int], int]] = []
    if dataset_name == "random":
        shared_prefix = [vocab_ids[rng.randrange(n_vocab)] for _ in range(random_prefix_len)]
        rem_len = random_input_len - random_prefix_len
        if rem_len < 0:
            raise ValueError("--random-prefix-len cannot exceed --random-input-len")
        for idx in range(num_prompts):
            suffix = [vocab_ids[rng.randrange(n_vocab)] for _ in range(rem_len)]
            if random_prefix_len == 0 and rem_len >= 2:
                # Encode request index into first two tokens so zero accidental prefix collisions occur
                suffix[0] = vocab_ids[idx % n_vocab]
                suffix[1] = vocab_ids[(idx // n_vocab + 1) % n_vocab]
            dataset.append((shared_prefix + suffix, random_output_len))
    elif dataset_name == "prefix_repetition":
        prefixes = [
            [vocab_ids[rng.randrange(n_vocab)] for _ in range(prefix_len)]
            for _ in range(num_prefixes)
        ]
        for idx in range(num_prompts):
            pfx = prefixes[idx % num_prefixes]
            sfx = [vocab_ids[rng.randrange(n_vocab)] for _ in range(suffix_len)]
            if suffix_len >= 2:
                sfx[0] = vocab_ids[idx % n_vocab]
                sfx[1] = vocab_ids[(idx // n_vocab + 1) % n_vocab]
            dataset.append((pfx + sfx, prefix_output_len))
    else:
        raise ValueError(f"Unsupported dataset_name: {dataset_name!r}")
    return dataset


async def send_streaming_completion(
    *,
    base_url: str,
    endpoint: str,
    model_id: str,
    prompt_ids: list[int],
    output_len: int,
    ignore_eos: bool,
    cache_salt: str | None = None,
    timeout_s: float = 300.0,
) -> RequestResult:
    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    use_ssl = parsed.scheme == "https"

    payload: dict[str, Any] = {
        "model": model_id,
        "prompt": prompt_ids,
        "max_tokens": output_len,
        "temperature": 0.0,
        "stream": True,
        "stream_options": {"include_usage": True},
        "ignore_eos": ignore_eos,
    }
    if cache_salt is not None:
        payload["cache_salt"] = cache_salt

    body = json.dumps(payload).encode("utf-8")
    req = (
        f"POST {endpoint} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        f"Content-Type: application/json\r\n"
        f"Accept: text/event-stream\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii") + body

    t_start = time.perf_counter()
    ttft_s: float | None = None
    last_tok_t: float | None = None
    itls_s: list[float] = []
    streamed_chunks = 0
    usage_prompt_tokens: int | None = None
    usage_completion_tokens: int | None = None

    writer: asyncio.StreamWriter | None = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=use_ssl),
            timeout=timeout_s,
        )
        writer.write(req)
        await asyncio.wait_for(writer.drain(), timeout=timeout_s)
        status, headers = await asyncio.wait_for(_read_http_headers(reader), timeout=timeout_s)
        if status != 200:
            err_lines = []
            async for line in _iter_http_body_lines(reader, headers):
                err_lines.append(line)
                if len(err_lines) >= 5:
                    break
            return RequestResult(
                ok=False,
                input_tokens=len(prompt_ids),
                output_tokens=0,
                ttft_s=None,
                e2el_s=None,
                tpot_s=None,
                itls_s=[],
                finish_time_s=None,
                error=f"HTTP {status}: {' '.join(err_lines)[:200]}",
            )

        async for raw_line in _iter_http_body_lines(reader, headers):
            line = raw_line.strip()
            if not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if not data_str or data_str == "[DONE]":
                continue
            try:
                obj = json.loads(data_str)
            except json.JSONDecodeError:
                continue

            usage = obj.get("usage")
            if isinstance(usage, dict):
                if usage.get("prompt_tokens") is not None:
                    usage_prompt_tokens = int(usage["prompt_tokens"])
                if usage.get("completion_tokens") is not None:
                    usage_completion_tokens = int(usage["completion_tokens"])

            choices = obj.get("choices") or []
            if choices:
                choice = choices[0]
                text = choice.get("text")
                if text is None and isinstance(choice.get("delta"), dict):
                    text = choice["delta"].get("content")
                if text:
                    now = time.perf_counter()
                    if ttft_s is None:
                        ttft_s = now - t_start
                    elif last_tok_t is not None:
                        itls_s.append(now - last_tok_t)
                    last_tok_t = now
                    streamed_chunks += 1

        t_end = time.perf_counter()
        e2el_s = t_end - t_start
        out_toks = usage_completion_tokens if usage_completion_tokens is not None else streamed_chunks
        in_toks = usage_prompt_tokens if usage_prompt_tokens is not None else len(prompt_ids)
        if ttft_s is None or out_toks <= 0:
            return RequestResult(
                ok=False,
                input_tokens=in_toks,
                output_tokens=0,
                ttft_s=None,
                e2el_s=e2el_s,
                tpot_s=None,
                itls_s=[],
                finish_time_s=t_end,
                error="Stream completed with zero generated tokens",
            )
        tpot_s = (e2el_s - ttft_s) / (out_toks - 1) if out_toks > 1 else 0.0
        return RequestResult(
            ok=True,
            input_tokens=in_toks,
            output_tokens=out_toks,
            ttft_s=ttft_s,
            e2el_s=e2el_s,
            tpot_s=max(0.0, tpot_s),
            itls_s=itls_s,
            finish_time_s=t_end,
        )
    except (OSError, TimeoutError, ValueError, RuntimeError, asyncio.IncompleteReadError) as exc:
        return RequestResult(
            ok=False,
            input_tokens=len(prompt_ids),
            output_tokens=0,
            ttft_s=None,
            e2el_s=None,
            tpot_s=None,
            itls_s=[],
            finish_time_s=None,
            error=str(exc),
        )
    finally:
        if writer is not None:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()


def compute_arrival_delays(
    *,
    num_prompts: int,
    request_rate: float,
    burstiness: float,
    ramp_up_strategy: str | None,
    ramp_up_start_rps: int | None,
    ramp_up_end_rps: int | None,
    seed: int,
) -> list[float]:
    """Return inter-arrival sleep delays (in seconds) before launching each request."""
    if ramp_up_strategy is None and math.isinf(request_rate):
        return [0.0] * num_prompts

    rng = random.Random(seed + 10007)
    delays: list[float] = []
    for i in range(num_prompts):
        if i == 0:
            delays.append(0.0)
            continue
        if ramp_up_strategy is not None:
            assert ramp_up_start_rps is not None and ramp_up_end_rps is not None
            progress = i / max(num_prompts - 1, 1)
            if ramp_up_strategy == "linear":
                rate = ramp_up_start_rps + (ramp_up_end_rps - ramp_up_start_rps) * progress
            else:
                start_r = max(float(ramp_up_start_rps), 0.1)
                rate = start_r * ((ramp_up_end_rps / start_r) ** progress)
            rate = max(rate, 0.1)
        else:
            rate = request_rate

        if burstiness == 1.0:
            delays.append(rng.expovariate(rate))
        else:
            # Gamma distribution with shape=burstiness, scale=1/(rate*burstiness)
            # matches vLLM serve.py burstiness parameter (mean = 1/rate).
            theta = 1.0 / (rate * burstiness)
            delays.append(rng.gammavariate(burstiness, theta))
    return delays


async def run_benchmark_async(args: argparse.Namespace) -> dict[str, Any]:
    if args.ramp_up_strategy is not None and args.request_rate is not None:
        raise ValueError("Cannot specify --request-rate alongside --ramp-up-strategy (matches vLLM v0.35.0).")

    goodput_targets = parse_goodput(args.goodput)
    vocab_ids = await discover_vocab_token_ids(args.base_url, args.model)

    prompts = build_prompt_dataset(
        dataset_name=args.dataset_name,
        vocab_ids=vocab_ids,
        num_prompts=args.num_prompts,
        seed=args.seed,
        random_input_len=args.random_input_len,
        random_output_len=args.random_output_len,
        random_prefix_len=args.random_prefix_len,
        prefix_len=args.prefix_repetition_prefix_len,
        suffix_len=args.prefix_repetition_suffix_len,
        num_prefixes=args.prefix_repetition_num_prefixes,
        prefix_output_len=args.prefix_repetition_output_len,
    )

    # Execute warmups BEFORE starting the measurement timer, using unique cache_salt per warmup
    if args.num_warmups > 0:
        warmup_prompts = build_prompt_dataset(
            dataset_name=args.dataset_name,
            vocab_ids=vocab_ids,
            num_prompts=args.num_warmups,
            seed=args.seed + 99991,
            random_input_len=args.random_input_len,
            random_output_len=args.random_output_len,
            random_prefix_len=args.random_prefix_len,
            prefix_len=args.prefix_repetition_prefix_len,
            suffix_len=args.prefix_repetition_suffix_len,
            num_prefixes=args.prefix_repetition_num_prefixes,
            prefix_output_len=args.prefix_repetition_output_len,
        )
        warm_sem = asyncio.Semaphore(args.max_concurrency or min(args.num_warmups, 16))

        async def _run_warmup(idx: int, prompt_ids: list[int], out_len: int) -> None:
            async with warm_sem:
                await send_streaming_completion(
                    base_url=args.base_url,
                    endpoint=args.endpoint,
                    model_id=args.model,
                    prompt_ids=prompt_ids,
                    output_len=out_len,
                    ignore_eos=args.ignore_eos,
                    cache_salt=f"warmup-{args.seed}-{idx}",
                )

        await asyncio.gather(*(_run_warmup(i, p, o) for i, (p, o) in enumerate(warmup_prompts)))

    effective_rate = float("inf") if args.request_rate is None else float(args.request_rate)
    delays = compute_arrival_delays(
        num_prompts=len(prompts),
        request_rate=effective_rate,
        burstiness=args.burstiness,
        ramp_up_strategy=args.ramp_up_strategy,
        ramp_up_start_rps=args.ramp_up_start_rps,
        ramp_up_end_rps=args.ramp_up_end_rps,
        seed=args.seed,
    )

    sem = asyncio.Semaphore(args.max_concurrency) if args.max_concurrency else None
    in_flight = 0
    max_in_flight = 0
    per_second_tokens: dict[int, int] = {}

    bench_start = time.perf_counter()

    async def _run_one(prompt_ids: list[int], out_len: int) -> RequestResult:
        nonlocal in_flight, max_in_flight
        if sem is not None:
            async with sem:
                in_flight += 1
                max_in_flight = max(max_in_flight, in_flight)
                try:
                    res = await send_streaming_completion(
                        base_url=args.base_url,
                        endpoint=args.endpoint,
                        model_id=args.model,
                        prompt_ids=prompt_ids,
                        output_len=out_len,
                        ignore_eos=args.ignore_eos,
                    )
                finally:
                    in_flight -= 1
        else:
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            try:
                res = await send_streaming_completion(
                    base_url=args.base_url,
                    endpoint=args.endpoint,
                    model_id=args.model,
                    prompt_ids=prompt_ids,
                    output_len=out_len,
                    ignore_eos=args.ignore_eos,
                )
            finally:
                in_flight -= 1
        if res.ok and res.finish_time_s is not None:
            sec_bucket = max(0, int(res.finish_time_s - bench_start))
            per_second_tokens[sec_bucket] = per_second_tokens.get(sec_bucket, 0) + res.output_tokens
        return res

    tasks: list[asyncio.Task[RequestResult]] = []
    for (p_ids, out_len), delay in zip(prompts, delays, strict=True):
        if delay > 0:
            await asyncio.sleep(delay)
        tasks.append(asyncio.create_task(_run_one(p_ids, out_len)))

    results = await asyncio.gather(*tasks)
    duration_s = max(time.perf_counter() - bench_start, 1e-9)

    ok_res = [r for r in results if r.ok]
    failed = len(results) - len(ok_res)
    completed = len(ok_res)
    total_input_tokens = sum(r.input_tokens for r in ok_res)
    total_output_tokens = sum(r.output_tokens for r in ok_res)

    ttfts = [r.ttft_s for r in ok_res if r.ttft_s is not None]
    tpots = [r.tpot_s for r in ok_res if r.tpot_s is not None]
    itls = [itl for r in ok_res for itl in r.itls_s]
    e2els = [r.e2el_s for r in ok_res if r.e2el_s is not None]

    good_count = 0
    for r in ok_res:
        is_good = True
        if "ttft" in goodput_targets and (r.ttft_s is None or r.ttft_s * 1000.0 > goodput_targets["ttft"]):
            is_good = False
        if "tpot" in goodput_targets and (r.tpot_s is None or r.tpot_s * 1000.0 > goodput_targets["tpot"]):
            is_good = False
        if "e2el" in goodput_targets and (r.e2el_s is None or r.e2el_s * 1000.0 > goodput_targets["e2el"]):
            is_good = False
        if is_good:
            good_count += 1

    ttft_stats = summarize_ms(ttfts)
    tpot_stats = summarize_ms(tpots)
    itl_stats = summarize_ms(itls)
    e2el_stats = summarize_ms(e2els)

    summary: dict[str, Any] = {
        "client_protocol_version": args.protocol_version,
        "duration": duration_s,
        "completed": completed,
        "failed": failed,
        "total_input_tokens": total_input_tokens,
        "total_output_tokens": total_output_tokens,
        "request_throughput": completed / duration_s,
        "request_goodput": good_count / duration_s,
        "output_throughput": total_output_tokens / duration_s,
        "total_token_throughput": (total_input_tokens + total_output_tokens) / duration_s,
        "max_output_tokens_per_s": float(max(per_second_tokens.values())) if per_second_tokens else 0.0,
        "max_concurrent_requests": max_in_flight,
    }
    for prefix, stats in (("ttft", ttft_stats), ("tpot", tpot_stats), ("itl", itl_stats), ("e2el", e2el_stats)):
        for stat_k, stat_v in stats.items():
            summary[f"{stat_k}_{prefix}_ms"] = stat_v

    if args.save_result:
        out_dir = Path(args.result_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / args.result_filename
        out_file.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    return summary


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Slim off-GPU serving benchmark client matching vLLM v0.35.0 protocol.")
    p.add_argument("--backend", default="openai")
    p.add_argument("--base-url", required=True)
    p.add_argument("--endpoint", default="/v1/completions")
    p.add_argument("--model", required=True)
    p.add_argument("--dataset-name", choices=["random", "prefix_repetition"], default="random")
    p.add_argument("--random-input-len", type=int, default=128)
    p.add_argument("--random-output-len", type=int, default=128)
    p.add_argument("--random-range-ratio", type=float, default=0.0)
    p.add_argument("--random-prefix-len", type=int, default=0)
    p.add_argument("--prefix-repetition-prefix-len", type=int, default=1024)
    p.add_argument("--prefix-repetition-suffix-len", type=int, default=256)
    p.add_argument("--prefix-repetition-num-prefixes", type=int, default=1)
    p.add_argument("--prefix-repetition-output-len", type=int, default=128)
    p.add_argument("--max-concurrency", type=int, default=None)
    p.add_argument("--request-rate", type=float, default=None)
    p.add_argument("--burstiness", type=float, default=1.0)
    p.add_argument("--ramp-up-strategy", choices=["linear", "exponential"], default=None)
    p.add_argument("--ramp-up-start-rps", type=int, default=None)
    p.add_argument("--ramp-up-end-rps", type=int, default=None)
    p.add_argument("--num-prompts", type=int, default=200)
    p.add_argument("--num-warmups", type=int, default=16)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--ignore-eos", action="store_true")
    p.add_argument("--goodput", nargs="*", default=[])
    p.add_argument("--percentile-metrics", default="ttft,tpot,itl,e2el")
    p.add_argument("--metric-percentiles", default="50,95,99")
    p.add_argument("--disable-tqdm", action="store_true")
    p.add_argument("--save-result", action="store_true")
    p.add_argument("--result-dir", default="/tmp/bench")
    p.add_argument("--result-filename", default="run.json")
    p.add_argument("--protocol-version", default=PROTOCOL_VERSION)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    summary = asyncio.run(run_benchmark_async(args))
    print(
        f"completed={summary['completed']} failed={summary['failed']} "
        f"out_tok/s={summary['output_throughput']:.1f} "
        f"goodput={summary['request_goodput']:.2f} rps "
        f"p95_ttft={summary['p95_ttft_ms']:.1f}ms p95_tpot={summary['p95_tpot_ms']:.2f}ms",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
