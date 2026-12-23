"""Unit tests for bench/harness/result.schema.json and validate_result.py."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from jsonschema import ValidationError

sys.path.insert(0, str(Path(__file__).parent))
from validate_result import summarize_trials, validate_result


def _sample_ok_result() -> dict:
    return {
        "schema_version": "1.0.0",
        "run_id": "20261226T140000Z-g5xl-short-chat-c64-t1",
        "outcome": "ok",
        "failure_reason": None,
        "rerun_of": None,
        "superseded_by": None,
        "provenance": {
            "region": "us-east-1",
            "availability_zone": "us-east-1a",
            "instance_type": "g5.xlarge",
            "capacity_type": "spot",
            "ami_id": "ami-0123456789abcdef0",
            "kubernetes_version": "v1.36.0-eks-example",
            "karpenter_version": "1.15.4",
            "gpu_name": "NVIDIA A10G",
            "gpu_driver_version": "550.127.05",
            "image_digest": "vllm/vllm-openai:v0.35.0@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56",
            "chart_version": "0.1.0",
            "model_id": "Qwen/Qwen2.5-1.5B-Instruct",
            "model_revision": "989aa7980e4cf806f80c7fef2b1adb7bc71aa306",
            "repo_commit_sha": "0b503c10b503c10b503c10b503c10b503c10b503",
            "command_line": [
                "vllm",
                "bench",
                "serve",
                "--dataset-name",
                "random",
                "--random-input-len",
                "128",
                "--random-output-len",
                "128",
                "--max-concurrency",
                "64",
                "--goodput",
                "ttft:500",
                "tpot:30",
                "--seed",
                "42",
                "--ignore-eos",
                "--num-warmups",
                "16",
            ],
            "started_at_utc": "2026-12-26T14:00:00Z",
            "ended_at_utc": "2026-12-26T14:03:20Z",
        },
        "engine": {
            "vllm_server_version": "0.35.0",
            "vllm_client_version": "0.35.0",
            "max_num_seqs": 256,
            "max_num_batched_tokens": 8192,
            "gpu_memory_utilization": 0.9,
            "max_model_len": 4096,
            "dtype": "bfloat16",
            "enable_prefix_caching": True,
            "kv_cache_size_tokens": 180000,
            "kv_cache_max_concurrency": 43.95,
            "kv_cache_startup_log_line": "GPU KV cache size: 180,000 tokens, Maximum concurrency for 4,096 tokens per request: 43.95x",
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
            "max_concurrency": 64,
            "request_rate_rps": None,
            "burstiness": None,
            "ramp_up_strategy": None,
            "ramp_up_start_rps": None,
            "ramp_up_end_rps": None,
            "num_prompts": 2000,
            "num_warmups": 16,
            "seed": 42,
            "ignore_eos": True,
            "trial_index": 1,
            "trial_count": 3,
            "goodput_targets_ms": {"ttft": 500, "tpot": 30},
        },
        "prices": {
            "currency": "USD",
            "spot_price_start_usd_hr": 0.35,
            "spot_price_end_usd_hr": 0.35,
            "spot_price_source": "aws ec2 describe-spot-price-history",
            "on_demand_price_usd_hr": 1.006,
            "on_demand_price_source": "aws pricing get-products",
            "retrieved_at_utc": "2026-12-26T14:03:21Z",
        },
        "spot_events": {
            "interruptions": 0,
            "insufficient_capacity_failures": 0,
            "minutes_of_work_redone": 0.0,
            "events": [],
        },
        "metrics": {
            "duration_s": 200.0,
            "completed": 2000,
            "failed": 0,
            "total_input_tokens": 256000,
            "total_output_tokens": 256000,
            "request_throughput_rps": 10.0,
            "request_goodput_rps": 9.8,
            "output_throughput_tok_s": 1280.0,
            "total_token_throughput_tok_s": 2560.0,
            "max_output_tokens_per_s": 1410.0,
            "max_concurrent_requests": 64,
            "ttft_ms": {"mean": 90.0, "median": 85.0, "std": 15.0, "p50": 85.0, "p95": 140.0, "p99": 180.0},
            "tpot_ms": {"mean": 18.0, "median": 17.5, "std": 2.0, "p50": 17.5, "p95": 22.0, "p99": 26.0},
            "itl_ms": {"mean": 18.0, "median": 17.5, "std": 2.5, "p50": 17.5, "p95": 23.0, "p99": 28.0},
            "e2el_ms": {"mean": 2380.0, "median": 2350.0, "std": 120.0, "p50": 2350.0, "p95": 2650.0, "p99": 2900.0},
        },
        "sla_evaluation": {
            "meets_p95_ttft": True,
            "meets_p95_tpot": True,
            "meets_all_p95_targets": True,
        },
    }


def test_valid_closed_loop_result():
    validate_result(_sample_ok_result())


def test_valid_shared_prefix_open_loop_poisson():
    r = _sample_ok_result()
    r["workload"].update(
        {
            "name": "shared-prefix",
            "dataset_name": "prefix_repetition",
            "input_tokens": 1280,
            "prefix_tokens": 1024,
            "suffix_tokens": 256,
            "num_prefixes": 1,
            "output_tokens": 128,
            "load_mode": "open_loop_poisson",
            "max_concurrency": None,
            "request_rate_rps": 8.0,
            "burstiness": 1.0,
        }
    )
    validate_result(r)


def test_valid_interrupted_run_without_metrics():
    r = _sample_ok_result()
    r["outcome"] = "interrupted"
    r["failure_reason"] = "EC2 spot interruption notice received 92s into trial."
    r["metrics"] = None
    r["spot_events"]["interruptions"] = 1
    r["spot_events"]["minutes_of_work_redone"] = 1.53
    r["spot_events"]["events"] = [
        {
            "timestamp_utc": "2026-12-26T14:01:32Z",
            "event_type": "spot_interruption",
            "detail": "Karpenter drained node after 2-minute EC2 interruption warning.",
        }
    ]
    r["sla_evaluation"] = {
        "meets_p95_ttft": False,
        "meets_p95_tpot": False,
        "meets_all_p95_targets": False,
    }
    validate_result(r)


def test_valid_on_demand_fallback_capacity():
    r = _sample_ok_result()
    r["provenance"]["capacity_type"] = "on-demand"
    validate_result(r)


def test_rejects_invalid_capacity_type():
    r = _sample_ok_result()
    r["provenance"]["capacity_type"] = "reserved"
    with pytest.raises(ValidationError):
        validate_result(r)


def test_rejects_unpinned_image_digest():
    r = _sample_ok_result()
    r["provenance"]["image_digest"] = "vllm/vllm-openai:v0.35.0"
    with pytest.raises(ValidationError):
        validate_result(r)


def test_rejects_ramp_up_with_request_rate():
    r = _sample_ok_result()
    r["workload"].update(
        {
            "load_mode": "open_loop_ramp_up",
            "max_concurrency": None,
            "request_rate_rps": 10.0,
            "burstiness": 1.0,
            "ramp_up_strategy": "linear",
            "ramp_up_start_rps": 2,
            "ramp_up_end_rps": 20,
        }
    )
    with pytest.raises(ValidationError):
        validate_result(r)


def test_rejects_mismatched_vllm_server_client_versions():
    r = _sample_ok_result()
    r["engine"]["vllm_client_version"] = "0.34.0"
    with pytest.raises(ValueError, match="must match"):
        validate_result(r)


def test_rejects_inconsistent_sla_evaluation():
    r = _sample_ok_result()
    r["metrics"]["ttft_ms"]["p95"] = 610.0
    with pytest.raises(ValueError, match="sla_evaluation"):
        validate_result(r)


def test_summarize_trials_median_minmax_and_rerun_rule():
    stable = summarize_trials([100.0, 102.0, 104.0])
    assert stable["median"] == 102.0
    assert stable["min"] == 100.0
    assert stable["max"] == 104.0
    assert stable["needs_rerun"] is False

    noisy = summarize_trials([95.0, 100.0, 112.0])
    assert noisy["median"] == 100.0
    assert noisy["needs_rerun"] is True


def test_experiment_label_allows_single_trial_but_official_requires_three():
    exp = _sample_ok_result()
    exp["experiment_label"] = "experiment-harness-smoke-test"
    exp["workload"]["trial_count"] = 1
    validate_result(exp)

    official = _sample_ok_result()
    official["experiment_label"] = None
    official["workload"]["trial_count"] = 1
    with pytest.raises(ValidationError):
        validate_result(official)


def test_valid_2xlarge_spot_and_slim_client_fields():
    r = _sample_ok_result()
    r["provenance"]["instance_type"] = "g5.2xlarge"
    r["provenance"]["client_image_digest"] = (
        "python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14"
    )
    r["provenance"]["client_placement"] = "system"
    r["engine"]["engine_restarted_before_case"] = True
    validate_result(r)

    r["provenance"]["instance_type"] = "g6.2xlarge"
    validate_result(r)


def test_committed_harness_experiment_files_validate_and_are_labeled():
    import json

    harness_dir = Path(__file__).resolve().parents[1] / "results" / "harness-test"
    files = sorted(harness_dir.glob("*.json"))
    assert files, "Expected harness-test experiment JSON files"
    for p in files:
        payload = json.loads(p.read_text(encoding="utf-8"))
        validate_result(payload)
        label = payload.get("experiment_label") or ""
        assert "experiment" in label.lower(), f"{p.name} must be labeled as an experiment"
