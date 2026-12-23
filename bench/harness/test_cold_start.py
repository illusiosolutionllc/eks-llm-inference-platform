"""Unit tests for Milestone 2.1 cold-start parser, schema validation, and report renderer."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from jsonschema import ValidationError

sys.path.insert(0, str(Path(__file__).parent))
from cold_start_parser import (
    compute_durations,
    extract_probe_settings,
    parse_go_duration,
    parse_pulled_event_message,
    parse_vllm_logs,
    render_cold_start_markdown,
    validate_cold_start_result,
)

SAMPLE_VLLM_LOGS = """
2026-12-18T18:03:20.000000000Z (EngineCore pid=108) INFO 12-18 18:03:20 [base_loader.py:149] Initializing model took 1.764004 seconds
2026-12-18T18:03:38.500000000Z (EngineCore pid=108) INFO 12-18 18:03:38 [weight_utils.py:505] Time spent downloading weights for Qwen/Qwen2.5-1.5B-Instruct: 13.538946 seconds
2026-12-18T18:03:38.600000000Z (EngineCore pid=108) INFO 12-18 18:03:38 [weight_utils.py:1090] Filesystem type for checkpoints: OVERLAY. Checkpoint size: 2.88 GiB. Available RAM: 7.81 GiB.
2026-12-18T18:03:47.600000000Z (EngineCore pid=108) INFO 12-18 18:03:47 [default_loader.py:572] Loading weights took 9.00 seconds
2026-12-18T18:03:47.700000000Z (EngineCore pid=108) INFO 12-18 18:03:47 [model_runner.py:461] Model loading took 2.97 GiB memory and 16.123116 seconds
2026-12-18T18:03:48.000000000Z (EngineCore pid=108) INFO 12-18 18:03:48 [monitor.py:40] [backbone] Starting torch.compile
2026-12-18T18:04:05.470000000Z (EngineCore pid=108) INFO 12-18 18:04:05 [monitor.py:62] [backbone] torch.compile and initial profiling/warmup run together took 17.47 s in total
2026-12-18T18:04:20.410000000Z (EngineCore pid=108) INFO 12-18 18:04:20 [core.py:445] init engine (profile, create kv cache, warmup model) took 32.71 s (compilation: 17.47 s)
2026-12-18T18:04:21.000000000Z INFO:     Application startup complete.
""".strip()


def _sample_fresh_run(run_index: int = 1) -> dict:
    vllm = parse_vllm_logs(SAMPLE_VLLM_LOGS)
    ts = {
        "pod_created": "2026-12-21T10:00:00Z",
        "nodeclaim_created": "2026-12-21T10:00:05Z",
        "nodeclaim_launched": "2026-12-21T10:00:08Z",
        "nodeclaim_registered": "2026-12-21T10:00:35Z",
        "nodeclaim_initialized": "2026-12-21T10:00:50Z",
        "node_ready": "2026-12-21T10:00:45Z",
        "pod_scheduled": "2026-12-21T10:00:52Z",
        "image_pulling": "2026-12-21T10:00:53Z",
        "image_pulled": "2026-12-21T10:06:16.733Z",
        "container_created": "2026-12-21T10:06:17Z",
        "container_started": "2026-12-21T10:06:21Z",
        "weights_download_start": "2026-12-21T10:06:45Z",
        "weights_download_end": "2026-12-21T10:06:58.539Z",
        "weights_loaded": "2026-12-21T10:07:07.539Z",
        "torch_compile_start": "2026-12-21T10:07:08Z",
        "torch_compile_end": "2026-12-21T10:07:25.470Z",
        "engine_init_done": "2026-12-21T10:07:40.250Z",
        "application_startup_complete": "2026-12-21T10:07:41Z",
        "pod_ready": "2026-12-21T10:07:49Z",
        "first_request_sent": "2026-12-21T10:07:51.000000Z",
        "first_request_first_token": "2026-12-21T10:07:51.145000Z",
    }
    durations = compute_durations(
        scenario="fresh-node",
        timestamps_utc=ts,
        kubelet_image_pull_s=323.733,
        vllm_parsed=vllm,
    )
    return {
        "schema_version": "1.0.0",
        "run_id": f"20261221T100000Z-g5xl-fresh-node-r{run_index}",
        "scenario": "fresh-node",
        "run_index": run_index,
        "outcome": "ok",
        "failure_reason": None,
        "provenance": {
            "region": "us-east-1",
            "availability_zone": "us-east-1a",
            "instance_type": "g5.xlarge",
            "capacity_type": "spot",
            "ami_id": "ami-06cbd68e90158f1e7",
            "kubernetes_version": "v1.36.7-eks-609cc31",
            "karpenter_version": "1.15.4",
            "gpu_name": "NVIDIA A10G",
            "gpu_driver_version": "580.196.11",
            "node_name": "ip-10-0-10-99.ec2.internal",
            "instance_id": "i-0123456789abcdef0",
            "nodeclaim_name": "gpu-spot-abcde",
            "repo_commit_sha": "043b6b4043b6b4043b6b4043b6b4043b6b4043b6",
        },
        "prices": {
            "currency": "USD",
            "spot_price_start_usd_hr": 0.6528,
            "spot_price_source": "aws ec2 describe-spot-price-history",
            "on_demand_price_usd_hr": 1.006,
            "on_demand_price_source": "aws pricing get-products",
            "retrieved_at_utc": "2026-12-21T10:07:52Z",
        },
        "artifact": {
            "image_digest": "vllm/vllm-openai:v0.35.0@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56",
            "image_size_bytes": 9998305618,
            "model_id": "Qwen/Qwen2.5-1.5B-Instruct",
            "model_revision": "989aa7980e4cf806f80c7fef2b1adb7bc71aa306",
            "model_size_bytes": 3092376453,
            "model_checkpoint_size_gib": 2.88,
            "chart_version": "0.1.0",
            "vllm_version": "0.35.0",
            "compile_cache": "cold",
            "weights_cache": "cold",
            "probes": {
                "startup": {
                    "path": "/health",
                    "port": "http",
                    "initialDelaySeconds": 15,
                    "periodSeconds": 10,
                    "timeoutSeconds": 5,
                    "failureThreshold": 60,
                    "successThreshold": 1,
                },
                "readiness": {
                    "path": "/health",
                    "port": "http",
                    "initialDelaySeconds": 0,
                    "periodSeconds": 10,
                    "timeoutSeconds": 5,
                    "failureThreshold": 3,
                    "successThreshold": 1,
                },
                "liveness": {
                    "path": "/health",
                    "port": "http",
                    "initialDelaySeconds": 0,
                    "periodSeconds": 30,
                    "timeoutSeconds": 5,
                    "failureThreshold": 3,
                    "successThreshold": 1,
                },
            },
        },
        "timestamps_utc": ts,
        "durations_s": durations,
        "first_request": {
            "ttft_ms": 145.0,
            "e2el_ms": 380.0,
            "http_status": 200,
            "completion_tokens": 24,
            "model": "Qwen/Qwen2.5-1.5B-Instruct",
        },
        "spot_events": {
            "interruptions": 0,
            "insufficient_capacity_failures": 0,
            "minutes_of_work_redone": 0.0,
            "events": [],
        },
    }


def test_parse_go_duration():
    assert parse_go_duration("5m23.733s") == 323.733
    assert parse_go_duration("42.5s") == 42.5
    assert parse_go_duration("1h2m3.4s") == 3723.4
    assert parse_go_duration("250ms") == 0.25


def test_parse_pulled_event_message_fresh_and_warm():
    msg_fresh = (
        'Successfully pulled image "vllm/vllm-openai:v0.35.0@sha256:626d4b15" '
        "in 5m23.733s (5m23.733s including waiting). Image size: 9998305618 bytes."
    )
    dur, size, cached = parse_pulled_event_message(msg_fresh)
    assert dur == 323.733
    assert size == 9998305618
    assert cached is False

    msg_warm = 'Container image "vllm/vllm-openai:v0.35.0@sha256:626d4b15" already present on machine and can be accessed by the pod'
    dur2, size2, cached2 = parse_pulled_event_message(msg_warm)
    assert dur2 == 0.0
    assert size2 is None
    assert cached2 is True


def test_parse_vllm_logs():
    parsed = parse_vllm_logs(SAMPLE_VLLM_LOGS)
    assert parsed["weights_download_s"] == 13.539
    assert parsed["weights_download_start"] == "2026-12-18T18:03:24.961054Z"
    assert parsed["model_checkpoint_size_gib"] == 2.88
    assert parsed["weights_load_s"] == 9.0
    assert parsed["torch_compile_s"] == 17.47
    assert parsed["engine_init_s"] == 32.71
    assert parsed["application_startup_complete"] == "2026-12-18T18:04:21.000000000Z"


def test_extract_probe_settings():
    probes = extract_probe_settings(
        {
            "startupProbe": {
                "httpGet": {"path": "/health", "port": "http"},
                "initialDelaySeconds": 15,
                "periodSeconds": 10,
                "timeoutSeconds": 5,
                "failureThreshold": 60,
            },
            "readinessProbe": {
                "httpGet": {"path": "/health", "port": "http"},
                "periodSeconds": 10,
                "timeoutSeconds": 5,
                "failureThreshold": 3,
            },
            "livenessProbe": {
                "httpGet": {"path": "/health", "port": "http"},
                "periodSeconds": 30,
                "timeoutSeconds": 5,
                "failureThreshold": 3,
            },
        }
    )
    assert probes["startup"]["initialDelaySeconds"] == 15
    assert probes["readiness"]["periodSeconds"] == 10
    assert probes["liveness"]["periodSeconds"] == 30


def test_fresh_and_warm_schema_validation_and_durations():
    fresh = _sample_fresh_run(1)
    validate_cold_start_result(fresh)
    d = fresh["durations_s"]
    assert d["gap_pod_created_to_nodeclaim_s"] == 5.0
    assert d["node_ready_s"] == 40.0
    assert d["gap_node_ready_to_pod_scheduled_s"] == 7.0
    assert d["kubelet_image_pull_s"] == 323.733
    assert d["gap_container_created_to_started_s"] == 4.0
    assert d["weights_download_to_loaded_s"] == 22.539
    assert d["engine_ready_s"] == 88.0
    assert d["startup_complete_to_pod_ready_s"] == 8.0
    assert d["total_pod_created_to_ready_s"] == 469.0

    warm = _sample_fresh_run(1)
    warm["scenario"] = "warm-node"
    warm["run_id"] = "20261221T103000Z-g5xl-warm-node-r1"
    warm["provenance"]["nodeclaim_name"] = None
    for k in (
        "nodeclaim_created",
        "nodeclaim_launched",
        "nodeclaim_registered",
        "nodeclaim_initialized",
        "node_ready",
        "image_pulling",
    ):
        warm["timestamps_utc"][k] = None
    warm["durations_s"] = compute_durations(
        scenario="warm-node",
        timestamps_utc=warm["timestamps_utc"],
        kubelet_image_pull_s=0.0,
        vllm_parsed=parse_vllm_logs(SAMPLE_VLLM_LOGS),
    )
    validate_cold_start_result(warm)
    assert warm["durations_s"]["node_ready_s"] is None
    assert warm["durations_s"]["image_pull_s"] == 0.0
    assert warm["artifact"]["compile_cache"] == "cold"


def test_rejects_unpinned_image_and_unknown_scenario():
    bad = _sample_fresh_run(1)
    bad["artifact"]["image_digest"] = "vllm/vllm-openai:v0.35.0"
    with pytest.raises(ValidationError):
        validate_cold_start_result(bad)

    bad2 = _sample_fresh_run(1)
    bad2["scenario"] = "hot-node"
    with pytest.raises(ValidationError):
        validate_cold_start_result(bad2)


def test_render_cold_start_markdown():
    runs = [_sample_fresh_run(1), _sample_fresh_run(2), _sample_fresh_run(3)]
    md = render_cold_start_markdown(runs, results_rel_dir="bench/results/cold-start/2026-12-21")
    assert "fresh-node" in md
    assert '"before" baseline' in md
    assert "469.0s (469.0–469.0s)" in md
    assert "145.0 ms (145.0–145.0 ms)" in md


def test_committed_cold_start_baseline_and_ecr_experiments_validate():
    import json

    results_root = Path(__file__).resolve().parents[1] / "results"
    baseline_files = sorted((results_root / "cold-start" / "2026-12-21").glob("*.json"))
    assert len(baseline_files) == 6
    for p in baseline_files:
        payload = json.loads(p.read_text(encoding="utf-8"))
        validate_cold_start_result(payload)
        assert payload.get("experiment_label") is None

    ecr_files = sorted((results_root / "cold-start-experiments" / "ecr-mirror").glob("*.json"))
    assert len(ecr_files) == 3
    for p in ecr_files:
        payload = json.loads(p.read_text(encoding="utf-8"))
        validate_cold_start_result(payload)
        label = payload.get("experiment_label") or ""
        assert "experiment" in label.lower(), f"{p.name} must be labeled as an experiment"
