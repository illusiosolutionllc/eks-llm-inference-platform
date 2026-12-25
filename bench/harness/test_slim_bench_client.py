"""Unit & integration tests for the slim off-GPU benchmark client against a mock SSE vLLM server."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
from pathlib import Path
from typing import Any, Self

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import run_bench
import slim_bench_client as client
from validate_result import validate_result


class MockVLLMServer:
    """Minimal asyncio HTTP/1.1 mock of vLLM's /tokenize and streaming /v1/completions endpoints."""

    def __init__(self, *, ttft_delay_s: float = 0.005, itl_delay_s: float = 0.002, chunked: bool = True) -> None:
        self.ttft_delay_s = ttft_delay_s
        self.itl_delay_s = itl_delay_s
        self.chunked = chunked
        self.received_completions: list[dict[str, Any]] = []
        self._server: asyncio.AbstractServer | None = None
        self.port: int = 0

    async def __aenter__(self) -> Self:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        sock = self._server.sockets[0]
        self.port = sock.getsockname()[1]
        return self

    async def __aexit__(self, *args: object) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            req_line = await reader.readline()
            if not req_line:
                return
            method, path, _ = req_line.decode("latin-1").strip().split(" ", 2)
            headers: dict[str, str] = {}
            while True:
                line = await reader.readline()
                if not line or line in (b"\r\n", b"\n"):
                    break
                k, v = line.decode("latin-1").split(":", 1)
                headers[k.strip().lower()] = v.strip()
            cl = int(headers.get("content-length", "0"))
            raw_body = await reader.readexactly(cl) if cl > 0 else b"{}"
            payload = json.loads(raw_body.decode("utf-8"))

            if method == "POST" and path == "/tokenize":
                words = str(payload.get("prompt", "")).split()
                tokens = [200 + i for i in range(max(len(words), 80))]
                resp_body = json.dumps({"tokens": tokens}).encode("utf-8")
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(resp_body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + resp_body
                )
                await writer.drain()
                return

            if method == "POST" and path == "/v1/completions":
                self.received_completions.append(payload)
                prompt = payload["prompt"]
                max_tokens = int(payload["max_tokens"])
                in_len = len(prompt) if isinstance(prompt, list) else len(str(prompt).split())

                if self.chunked:
                    writer.write(
                        b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                        b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                    )
                    await writer.drain()

                    async def send_chunk(text: str) -> None:
                        data = text.encode("utf-8")
                        writer.write(f"{len(data):x}\r\n".encode("ascii") + data + b"\r\n")
                        await writer.drain()

                    await asyncio.sleep(self.ttft_delay_s)
                    for i in range(max_tokens):
                        if i > 0:
                            await asyncio.sleep(self.itl_delay_s)
                        ev = {"choices": [{"text": f"t{i}", "index": 0}]}
                        await send_chunk(f"data: {json.dumps(ev)}\n\n")
                    usage_ev = {
                        "choices": [],
                        "usage": {
                            "prompt_tokens": in_len,
                            "completion_tokens": max_tokens,
                            "total_tokens": in_len + max_tokens,
                        },
                    }
                    await send_chunk(f"data: {json.dumps(usage_ev)}\n\n")
                    await send_chunk("data: [DONE]\n\n")
                    writer.write(b"0\r\n\r\n")
                    await writer.drain()
                else:
                    parts: list[str] = []
                    await asyncio.sleep(self.ttft_delay_s)
                    for i in range(max_tokens):
                        parts.append(f"data: {json.dumps({'choices': [{'text': f't{i}', 'index': 0}]})}\n\n")
                    usage_ev = {
                        "choices": [],
                        "usage": {"prompt_tokens": in_len, "completion_tokens": max_tokens},
                    }
                    parts.append(f"data: {json.dumps(usage_ev)}\n\n")
                    parts.append("data: [DONE]\n\n")
                    raw = "".join(parts).encode("utf-8")
                    writer.write(
                        b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                        + f"Content-Length: {len(raw)}\r\nConnection: close\r\n\r\n".encode("ascii")
                        + raw
                    )
                    await writer.drain()
                return

            writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()


def test_slim_client_closed_loop_random_warmups_and_schema(tmp_path: Path):
    async def _run():
        async with MockVLLMServer(ttft_delay_s=0.005, itl_delay_s=0.001, chunked=True) as srv:
            argv = [
                "--base-url",
                srv.base_url,
                "--model",
                "Qwen/Qwen2.5-1.5B-Instruct",
                "--dataset-name",
                "random",
                "--random-input-len",
                "128",
                "--random-output-len",
                "8",
                "--random-range-ratio",
                "0.0",
                "--random-prefix-len",
                "0",
                "--max-concurrency",
                "4",
                "--num-prompts",
                "6",
                "--num-warmups",
                "2",
                "--seed",
                "42",
                "--ignore-eos",
                "--goodput",
                "ttft:500",
                "tpot:30",
                "--save-result",
                "--result-dir",
                str(tmp_path),
                "--result-filename",
                "run.json",
            ]
            args = client.build_arg_parser().parse_args(argv)
            summary = await client.run_benchmark_async(args)
            return summary, srv.received_completions

    summary, calls = asyncio.run(_run())
    # 2 warmups + 6 measured calls
    assert len(calls) == 8
    warmups = [c for c in calls if "cache_salt" in c]
    measured = [c for c in calls if "cache_salt" not in c]
    assert len(warmups) == 2
    assert len({w["cache_salt"] for w in warmups}) == 2
    assert len(measured) == 6
    assert all(len(m["prompt"]) == 128 and m["max_tokens"] == 8 and m["ignore_eos"] is True for m in measured)
    # Every random prompt has a unique prefix (no accidental prefix-cache overlap)
    assert len({tuple(m["prompt"][:2]) for m in measured}) == 6

    assert summary["completed"] == 6
    assert summary["failed"] == 0
    assert summary["total_input_tokens"] == 6 * 128
    assert summary["total_output_tokens"] == 6 * 8
    assert summary["request_goodput"] == summary["request_throughput"]
    assert (tmp_path / "run.json").exists()

    # Verify seamless mapping into result.schema.json
    metrics = run_bench.map_vllm_metrics(summary)
    record = {
        "schema_version": "1.0.0",
        "run_id": "20261226T140000Z-g52xl-short-chat-c4-t1",
        "outcome": "ok",
        "failure_reason": None,
        "rerun_of": None,
        "superseded_by": None,
        "experiment_label": None,
        "provenance": {
            "region": "us-east-1",
            "availability_zone": "us-east-1c",
            "instance_type": "g5.2xlarge",
            "capacity_type": "spot",
            "ami_id": "ami-06cbd68e90158f1e7",
            "kubernetes_version": "v1.36.7-eks-609cc31",
            "karpenter_version": "1.15.4",
            "gpu_name": "NVIDIA A10G",
            "gpu_driver_version": "580.196.11",
            "image_digest": run_bench.VLLM_IMAGE,
            "client_image_digest": run_bench.SLIM_CLIENT_IMAGE,
            "client_placement": "system",
            "chart_version": "0.1.0",
            "model_id": "Qwen/Qwen2.5-1.5B-Instruct",
            "model_revision": "989aa7980e4cf806f80c7fef2b1adb7bc71aa306",
            "repo_commit_sha": "44a05e42422a2234c4c79dcca7977c382af605ae",
            "command_line": ["python3", "/bench/slim_bench_client.py"],
            "started_at_utc": "2026-12-26T14:00:00Z",
            "ended_at_utc": "2026-12-26T14:01:00Z",
        },
        "engine": {
            "vllm_server_version": "0.35.0",
            "vllm_client_version": summary["client_protocol_version"],
            "max_num_seqs": 256,
            "max_num_batched_tokens": 8192,
            "gpu_memory_utilization": 0.9,
            "max_model_len": 4096,
            "dtype": "bfloat16",
            "enable_prefix_caching": True,
            "engine_restarted_before_case": True,
            "kv_cache_size_tokens": 591872,
            "kv_cache_max_concurrency": 144.5,
            "kv_cache_startup_log_line": "GPU KV cache size: 591,872 tokens",
        },
        "workload": {
            "name": "short-chat",
            "dataset_name": "random",
            "input_tokens": 128,
            "prefix_tokens": 0,
            "suffix_tokens": None,
            "num_prefixes": None,
            "output_tokens": 128,
            "load_mode": "closed_loop",
            "max_concurrency": 4,
            "request_rate_rps": None,
            "burstiness": None,
            "ramp_up_strategy": None,
            "ramp_up_start_rps": None,
            "ramp_up_end_rps": None,
            "num_prompts": 6,
            "num_warmups": 2,
            "seed": 42,
            "ignore_eos": True,
            "trial_index": 1,
            "trial_count": 3,
            "goodput_targets_ms": {"ttft": 500, "tpot": 30},
        },
        "prices": {
            "currency": "USD",
            "spot_price_start_usd_hr": 0.8356,
            "spot_price_end_usd_hr": 0.8356,
            "spot_price_source": "aws ec2 describe-spot-price-history",
            "on_demand_price_usd_hr": 1.212,
            "on_demand_price_source": "aws pricing get-products",
            "retrieved_at_utc": "2026-12-26T14:01:00Z",
        },
        "spot_events": {
            "interruptions": 0,
            "insufficient_capacity_failures": 0,
            "minutes_of_work_redone": 0.0,
            "events": [],
        },
        "metrics": metrics,
        "sla_evaluation": {
            "meets_p95_ttft": metrics["ttft_ms"]["p95"] <= 500,
            "meets_p95_tpot": metrics["tpot_ms"]["p95"] <= 30,
            "meets_all_p95_targets": metrics["ttft_ms"]["p95"] <= 500 and metrics["tpot_ms"]["p95"] <= 30,
        },
    }
    validate_result(record)


def test_slim_client_shared_prefix_and_goodput_rejection():
    async def _run():
        # Force 40ms TTFT against a tight 15ms goodput bound so request_goodput == 0
        async with MockVLLMServer(ttft_delay_s=0.040, itl_delay_s=0.001, chunked=True) as srv:
            argv = [
                "--base-url",
                srv.base_url,
                "--model",
                "Qwen/Qwen2.5-1.5B-Instruct",
                "--dataset-name",
                "prefix_repetition",
                "--prefix-repetition-prefix-len",
                "64",
                "--prefix-repetition-suffix-len",
                "16",
                "--prefix-repetition-num-prefixes",
                "1",
                "--prefix-repetition-output-len",
                "6",
                "--request-rate",
                "200",
                "--burstiness",
                "1.0",
                "--num-prompts",
                "4",
                "--num-warmups",
                "0",
                "--seed",
                "7",
                "--ignore-eos",
                "--goodput",
                "ttft:15",
                "tpot:30",
            ]
            args = client.build_arg_parser().parse_args(argv)
            summary = await client.run_benchmark_async(args)
            return summary, srv.received_completions

    summary, calls = asyncio.run(_run())
    assert len(calls) == 4
    # All 4 share the exact same 64-token prefix, with 4 distinct 16-token suffixes
    prefixes = {tuple(c["prompt"][:64]) for c in calls}
    suffixes = {tuple(c["prompt"][64:]) for c in calls}
    assert len(prefixes) == 1
    assert len(suffixes) == 4
    assert summary["completed"] == 4
    assert summary["request_goodput"] == 0.0
    assert summary["p95_ttft_ms"] >= 35.0


def test_slim_client_rejects_request_rate_with_ramp_up():
    async def _run():
        args = client.build_arg_parser().parse_args(
            [
                "--base-url",
                "http://127.0.0.1:9",
                "--model",
                "Qwen/Qwen2.5-1.5B-Instruct",
                "--request-rate",
                "4",
                "--ramp-up-strategy",
                "linear",
                "--ramp-up-start-rps",
                "1",
                "--ramp-up-end-rps",
                "8",
            ]
        )
        await client.run_benchmark_async(args)

    with pytest.raises(ValueError, match="Cannot specify --request-rate alongside --ramp-up-strategy"):
        asyncio.run(_run())
