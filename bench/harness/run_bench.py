#!/usr/bin/env python3
"""Serving benchmark harness (`make bench`) driving `vllm bench serve` on EKS.

Deploys `platform/charts/vllm` on each target GPU instance type in turn, waits for
`/health` Ready, runs `vllm bench serve` from a client pod on the non-GPU `system`
nodes using the exact same digest-pinned vLLM image, attaches provenance, engine
config, live AWS spot/on-demand prices, and spot events, and writes schema-validated
raw JSON files under `bench/results/` (or `--out-dir` for experiments).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from validate_result import validate_result

ROOT_DIR = Path(__file__).resolve().parents[2]
CHART_DIR = ROOT_DIR / "platform" / "charts" / "vllm"
VLLM_IMAGE = (
    "vllm/vllm-openai:v0.35.0@"
    "sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56"
)
SLIM_CLIENT_IMAGE = (
    "python:3.12-slim@"
    "sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14"
)
SLIM_CLIENT_SCRIPT_PATH = Path(__file__).with_name("slim_bench_client.py")
SLIM_CLIENT_CM_NAME = "bench-slim-client-script"
VLLM_VERSION = "0.35.0"
CHART_VERSION = "0.1.0"
KARPENTER_VERSION = "1.15.4"

RESULT_BEGIN = "===VLLM_BENCH_RESULT_JSON_BEGIN==="
RESULT_END = "===VLLM_BENCH_RESULT_JSON_END==="

_KV_CACHE_RE = re.compile(
    r"GPU KV cache size:\s*([0-9,]+)\s*tokens,\s*Maximum concurrency for [0-9,]+ tokens per request:\s*([0-9.]+)x"
)

WORKLOAD_SPECS: dict[str, dict[str, Any]] = {
    "short-chat": {
        "name": "short-chat",
        "dataset_name": "random",
        "input_tokens": 128,
        "prefix_tokens": 0,
        "suffix_tokens": None,
        "num_prefixes": None,
        "output_tokens": 128,
        "goodput_targets_ms": {"ttft": 500, "tpot": 30},
    },
    "long-context": {
        "name": "long-context",
        "dataset_name": "random",
        "input_tokens": 2048,
        "prefix_tokens": 0,
        "suffix_tokens": None,
        "num_prefixes": None,
        "output_tokens": 256,
        "goodput_targets_ms": {"ttft": 2000, "tpot": 100},
    },
    "shared-prefix": {
        "name": "shared-prefix",
        "dataset_name": "prefix_repetition",
        "input_tokens": 1280,
        "prefix_tokens": 1024,
        "suffix_tokens": 256,
        "num_prefixes": 1,
        "output_tokens": 128,
        "goodput_targets_ms": {"ttft": 500, "tpot": 30},
    },
}


def run_cmd(args: list[str], *, check: bool = True, timeout: int = 300, stdin: str | None = None) -> str:
    res = subprocess.run(
        args,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if check and res.returncode != 0:
        raise RuntimeError(
            f"Command failed ({res.returncode}): {' '.join(args)}\n"
            f"stdout: {res.stdout}\nstderr: {res.stderr}"
        )
    return res.stdout


def kubectl_json(args: list[str], *, check: bool = True) -> dict[str, Any]:
    out = run_cmd(["kubectl", *args, "-o", "json"], check=check)
    return json.loads(out) if out.strip() else {}


def utc_now_str() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def git_commit_sha() -> str:
    return run_cmd(["git", "-C", str(ROOT_DIR), "rev-parse", "HEAD"]).strip()


def get_kube_server_version() -> str:
    data = kubectl_json(["version"])
    return str((data.get("serverVersion") or {}).get("gitVersion", "unknown"))


def fetch_live_spot_price(region: str, instance_type: str, az: str | None) -> float:
    start = (datetime.now(UTC) - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cmd = [
        "aws",
        "ec2",
        "describe-spot-price-history",
        "--region",
        region,
        "--instance-types",
        instance_type,
        "--product-descriptions",
        "Linux/UNIX",
        "--start-time",
        start,
        "--output",
        "json",
    ]
    if az:
        cmd.extend(["--availability-zone", az])
    out = run_cmd(cmd, check=True)
    items = json.loads(out).get("SpotPriceHistory") or []
    if not items:
        raise RuntimeError(f"No spot price history returned for {instance_type} in {az or region}")
    latest = max(items, key=lambda x: x["Timestamp"])
    return float(latest["SpotPrice"])


def fetch_live_on_demand_price(region: str, instance_type: str) -> float:
    location_map = {
        "us-east-1": "US East (N. Virginia)",
        "us-east-2": "US East (Ohio)",
        "us-west-2": "US West (Oregon)",
    }
    loc = location_map.get(region)
    if not loc:
        raise ValueError(f"Unsupported region for Price List mapping: {region}")
    out = run_cmd(
        [
            "aws",
            "pricing",
            "get-products",
            "--region",
            "us-east-1",
            "--service-code",
            "AmazonEC2",
            "--filters",
            f"Type=TERM_MATCH,Field=instanceType,Value={instance_type}",
            f"Type=TERM_MATCH,Field=location,Value={loc}",
            "Type=TERM_MATCH,Field=operatingSystem,Value=Linux",
            "Type=TERM_MATCH,Field=tenancy,Value=Shared",
            "Type=TERM_MATCH,Field=capacitystatus,Value=Used",
            "Type=TERM_MATCH,Field=preInstalledSw,Value=NA",
            "--query",
            "PriceList[0]",
            "--output",
            "text",
        ]
    ).strip()
    product = json.loads(out)
    terms = next(iter(product["terms"]["OnDemand"].values()))
    dim = next(iter(terms["priceDimensions"].values()))
    return float(dim["pricePerUnit"]["USD"])


def inspect_vllm_server(namespace: str, pod_name: str, model_id: str) -> dict[str, Any]:
    pod = kubectl_json(["get", "pod", pod_name, "-n", namespace])
    container = (pod["spec"]["containers"] or [{}])[0]
    args = container.get("args") or []

    def arg_val(flag: str, default: Any = None) -> Any:
        for i, a in enumerate(args):
            if a == flag and i + 1 < len(args):
                return args[i + 1]
        return default

    enable_prefix = "--no-enable-prefix-caching" not in args

    gpu_out = run_cmd(
        [
            "kubectl",
            "exec",
            "-n",
            namespace,
            pod_name,
            "--",
            "nvidia-smi",
            "--query-gpu=name,driver_version",
            "--format=csv,noheader",
        ]
    ).strip()
    gpu_name, gpu_driver = [p.strip() for p in gpu_out.splitlines()[0].split(",", 1)]

    py_probe = f"""
import json, os, vllm
model_dir = "models--" + {model_id!r}.replace("/", "--")
ref_file = os.path.join("/root/.cache/huggingface/hub", model_dir, "refs", "main")
rev = open(ref_file, encoding="utf-8").read().strip() if os.path.exists(ref_file) else "unknown"
print(json.dumps({{"model_revision": rev, "vllm_version": getattr(vllm, "__version__", {VLLM_VERSION!r})}}))
""".strip()
    probe_json = json.loads(
        run_cmd(["kubectl", "exec", "-n", namespace, pod_name, "--", "python3", "-c", py_probe]).strip()
    )

    logs = run_cmd(["kubectl", "logs", "-n", namespace, pod_name, "--tail=400"], check=False)
    kv_tokens = None
    kv_max_conc = None
    kv_line = None
    for line in logs.splitlines():
        m = _KV_CACHE_RE.search(line)
        if m:
            kv_tokens = int(m.group(1).replace(",", ""))
            kv_max_conc = float(m.group(2))
            kv_line = line.strip()

    return {
        "image_digest": str(container.get("image", VLLM_IMAGE)),
        "gpu_name": gpu_name,
        "gpu_driver_version": gpu_driver,
        "model_revision": probe_json["model_revision"],
        "vllm_server_version": probe_json["vllm_version"],
        "max_num_seqs": int(arg_val("--max-num-seqs", 256)),
        "max_num_batched_tokens": int(arg_val("--max-num-batched-tokens", 8192)),
        "gpu_memory_utilization": float(arg_val("--gpu-memory-utilization", 0.9)),
        "max_model_len": int(arg_val("--max-model-len", 4096)),
        "dtype": str(arg_val("--dtype", "bfloat16")),
        "enable_prefix_caching": enable_prefix,
        "kv_cache_size_tokens": kv_tokens,
        "kv_cache_max_concurrency": kv_max_conc,
        "kv_cache_startup_log_line": kv_line,
    }


def build_bench_argv(
    *,
    base_url: str,
    model_id: str,
    workload_spec: dict[str, Any],
    load_mode: str,
    max_concurrency: int | None,
    request_rate_rps: float | None,
    burstiness: float | None,
    ramp_up_strategy: str | None,
    ramp_up_start_rps: int | None,
    ramp_up_end_rps: int | None,
    num_prompts: int,
    num_warmups: int,
    seed: int,
    use_slim_client: bool = True,
) -> list[str]:
    targets = workload_spec["goodput_targets_ms"]
    prefix = ["python3", "/bench/slim_bench_client.py"] if use_slim_client else ["vllm", "bench", "serve"]
    argv = [
        *prefix,
        "--backend",
        "openai",
        "--base-url",
        base_url,
        "--endpoint",
        "/v1/completions",
        "--model",
        model_id,
        "--dataset-name",
        workload_spec["dataset_name"],
    ]
    if workload_spec["dataset_name"] == "random":
        argv.extend(
            [
                "--random-input-len",
                str(workload_spec["input_tokens"]),
                "--random-output-len",
                str(workload_spec["output_tokens"]),
                "--random-range-ratio",
                "0.0",
                "--random-prefix-len",
                "0",
            ]
        )
    else:
        argv.extend(
            [
                "--prefix-repetition-prefix-len",
                str(workload_spec["prefix_tokens"]),
                "--prefix-repetition-suffix-len",
                str(workload_spec["suffix_tokens"]),
                "--prefix-repetition-num-prefixes",
                str(workload_spec["num_prefixes"]),
                "--prefix-repetition-output-len",
                str(workload_spec["output_tokens"]),
            ]
        )

    if load_mode == "closed_loop":
        assert max_concurrency is not None
        argv.extend(["--max-concurrency", str(max_concurrency)])
    elif load_mode == "open_loop_poisson":
        assert request_rate_rps is not None
        argv.extend(["--request-rate", str(request_rate_rps), "--burstiness", str(burstiness or 1.0)])
    elif load_mode == "open_loop_ramp_up":
        assert ramp_up_strategy is not None and ramp_up_start_rps is not None and ramp_up_end_rps is not None
        argv.extend(
            [
                "--ramp-up-strategy",
                ramp_up_strategy,
                "--ramp-up-start-rps",
                str(ramp_up_start_rps),
                "--ramp-up-end-rps",
                str(ramp_up_end_rps),
                "--burstiness",
                str(burstiness or 1.0),
            ]
        )
    else:
        raise ValueError(f"Unsupported load_mode: {load_mode}")

    argv.extend(
        [
            "--num-prompts",
            str(num_prompts),
            "--num-warmups",
            str(num_warmups),
            "--seed",
            str(seed),
            "--ignore-eos",
            "--goodput",
            f"ttft:{targets['ttft']}",
            f"tpot:{targets['tpot']}",
            "--percentile-metrics",
            "ttft,tpot,itl,e2el",
            "--metric-percentiles",
            "50,95,99",
            "--disable-tqdm",
            "--save-result",
            "--result-dir",
            "/tmp/bench",
            "--result-filename",
            "run.json",
        ]
    )
    return argv


def pick_system_client_node() -> str | None:
    nodes = kubectl_json(["get", "nodes", "-l", "workload=system"]).get("items") or []
    for n in sorted(nodes, key=lambda x: (x.get("metadata") or {}).get("name", "")):
        conds = {c["type"]: c["status"] for c in (n.get("status") or {}).get("conditions", [])}
        if conds.get("Ready") == "True" and conds.get("DiskPressure") != "True":
            return str(n["metadata"]["name"])
    return None


def sync_slim_client_configmap(namespace: str) -> None:
    cm = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": SLIM_CLIENT_CM_NAME, "namespace": namespace},
        "data": {"slim_bench_client.py": SLIM_CLIENT_SCRIPT_PATH.read_text(encoding="utf-8")},
    }
    run_cmd(["kubectl", "apply", "-f", "-"], stdin=json.dumps(cm))


def delete_slim_client_configmap(namespace: str) -> None:
    run_cmd(
        ["kubectl", "delete", "configmap", SLIM_CLIENT_CM_NAME, "-n", namespace, "--ignore-not-found"],
        check=False,
    )


def run_bench_client_pod(
    *,
    namespace: str,
    pod_name: str,
    client_image: str,
    bench_argv: list[str],
    use_slim_client: bool = True,
    client_node_name: str | None = None,
    client_node_selector: dict[str, str] | None = None,
    client_tolerations: list[dict[str, Any]] | None = None,
    timeout_s: int = 1200,
) -> tuple[dict[str, Any], str]:
    """Run serving benchmark client pod and return (result_json, client_version)."""
    run_cmd(["kubectl", "delete", "pod", pod_name, "-n", namespace, "--ignore-not-found"], check=False)

    if use_slim_client:
        shell_cmd = (
            "set -euo pipefail; "
            "mkdir -p /tmp/bench; "
            f'echo "VLLM_CLIENT_VERSION={VLLM_VERSION}"; '
            + " ".join(shlex.quote(a) for a in bench_argv)
            + f"; echo '{RESULT_BEGIN}'; cat /tmp/bench/run.json; echo ''; echo '{RESULT_END}'"
        )
        resources = {
            "requests": {"cpu": "250m", "memory": "256Mi"},
            "limits": {"cpu": "1000m", "memory": "1Gi"},
        }
    else:
        shell_cmd = (
            "set -euo pipefail; "
            "mkdir -p /tmp/bench; "
            "CLIENT_VER=$(python3 -c 'import vllm; print(vllm.__version__)'); "
            'echo "VLLM_CLIENT_VERSION=${CLIENT_VER}"; '
            + " ".join(shlex.quote(a) for a in bench_argv)
            + f"; echo '{RESULT_BEGIN}'; cat /tmp/bench/run.json; echo ''; echo '{RESULT_END}'"
        )
        resources = {
            "requests": {"cpu": "500m", "memory": "1Gi"},
            "limits": {"cpu": "1500m", "memory": "2500Mi"},
        }

    container_spec: dict[str, Any] = {
        "name": "bench-client",
        "image": client_image,
        "imagePullPolicy": "IfNotPresent",
        "command": ["bash", "-c", shell_cmd],
        "resources": resources,
    }
    pod_spec: dict[str, Any] = {
        "restartPolicy": "Never",
        "enableServiceLinks": False,
        "nodeSelector": client_node_selector or {"workload": "system"},
        "containers": [container_spec],
    }
    if use_slim_client:
        container_spec["volumeMounts"] = [{"name": "slim-client", "mountPath": "/bench", "readOnly": True}]
        pod_spec["volumes"] = [{"name": "slim-client", "configMap": {"name": SLIM_CLIENT_CM_NAME}}]
    if client_node_name:
        pod_spec["nodeName"] = client_node_name
    if client_tolerations:
        pod_spec["tolerations"] = client_tolerations

    pod_manifest = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": pod_name, "namespace": namespace, "labels": {"app": "vllm-bench-client"}},
        "spec": pod_spec,
    }

    run_cmd(["kubectl", "apply", "-f", "-"], stdin=json.dumps(pod_manifest))

    deadline = time.monotonic() + timeout_s
    phase = "Pending"
    last_status_note = ""
    while time.monotonic() < deadline:
        pod = kubectl_json(["get", "pod", pod_name, "-n", namespace])
        status = pod.get("status") or {}
        phase = status.get("phase", "Pending")
        reason = status.get("reason") or ""
        c_statuses = status.get("containerStatuses") or []
        waiting_reason = ""
        if c_statuses:
            waiting = (c_statuses[0].get("state") or {}).get("waiting") or {}
            waiting_reason = waiting.get("reason") or ""
            waiting_msg = waiting.get("message") or ""
            if waiting_reason in {"ErrImagePull", "ImagePullBackOff", "CreateContainerConfigError"}:
                note = f"{waiting_reason}: {waiting_msg}"
                if note != last_status_note:
                    print(f"    [client-pod] {note}", flush=True)
                    last_status_note = note
        if phase in {"Succeeded", "Failed"}:
            break
        if reason == "Evicted":
            phase = "Evicted"
            break
        time.sleep(5)

    logs = run_cmd(["kubectl", "logs", "-n", namespace, pod_name], check=False)
    pod_desc = ""
    if phase != "Succeeded":
        pod_desc = run_cmd(["kubectl", "describe", "pod", pod_name, "-n", namespace], check=False)
    run_cmd(["kubectl", "delete", "pod", pod_name, "-n", namespace, "--ignore-not-found"], check=False)

    if phase != "Succeeded":
        raise RuntimeError(
            f"Benchmark client pod {pod_name} ended in phase={phase}.\n"
            f"Describe tail:\n{pod_desc[-1500:]}\nLogs:\n{logs[-2000:]}"
        )

    client_ver = VLLM_VERSION
    for line in logs.splitlines():
        if line.startswith("VLLM_CLIENT_VERSION="):
            client_ver = line.split("=", 1)[1].strip()
            break

    start_idx = logs.find(RESULT_BEGIN)
    end_idx = logs.find(RESULT_END)
    if start_idx == -1 or end_idx == -1 or end_idx <= start_idx:
        raise RuntimeError(f"Could not locate saved result JSON in client logs.\nLogs:\n{logs[-2000:]}")

    raw_json_str = logs[start_idx + len(RESULT_BEGIN) : end_idx].strip()
    return json.loads(raw_json_str), client_ver


def map_vllm_metrics(raw: dict[str, Any]) -> dict[str, Any]:
    def lat_block(prefix: str) -> dict[str, float]:
        return {
            "mean": float(raw[f"mean_{prefix}_ms"]),
            "median": float(raw[f"median_{prefix}_ms"]),
            "std": float(raw[f"std_{prefix}_ms"]),
            "p50": float(raw[f"p50_{prefix}_ms"]),
            "p95": float(raw[f"p95_{prefix}_ms"]),
            "p99": float(raw[f"p99_{prefix}_ms"]),
        }

    return {
        "duration_s": float(raw["duration"]),
        "completed": int(raw["completed"]),
        "failed": int(raw.get("failed", 0)),
        "total_input_tokens": int(raw["total_input_tokens"]),
        "total_output_tokens": int(raw["total_output_tokens"]),
        "request_throughput_rps": float(raw["request_throughput"]),
        "request_goodput_rps": float(raw["request_goodput"]),
        "output_throughput_tok_s": float(raw["output_throughput"]),
        "total_token_throughput_tok_s": float(raw["total_token_throughput"]),
        "max_output_tokens_per_s": (
            float(raw["max_output_tokens_per_s"])
            if raw.get("max_output_tokens_per_s") is not None
            else None
        ),
        "max_concurrent_requests": (
            int(raw["max_concurrent_requests"])
            if raw.get("max_concurrent_requests") is not None
            else None
        ),
        "ttft_ms": lat_block("ttft"),
        "tpot_ms": lat_block("tpot"),
        "itl_ms": lat_block("itl"),
        "e2el_ms": lat_block("e2el"),
    }


INSTANCE_VALUES_FILES: dict[str, str] = {
    "g5.2xlarge": "values-g5-2xl.yaml",
    "g6.2xlarge": "values-g6-2xl.yaml",
    "g5.xlarge": "values-g5xl.yaml",
    "g6.xlarge": "values-g6xl.yaml",
}


def wait_for_zero_gpu_nodeclaims(timeout_s: int = 600) -> None:
    """Wait until Karpenter removes all gpu-spot NodeClaims (required between 8-vCPU 2xlarge instances)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        ncs = kubectl_json(["get", "nodeclaims", "-l", "karpenter.sh/nodepool=gpu-spot"], check=False).get("items") or []
        if not ncs:
            return
        print(f"    waiting for {len(ncs)} GPU NodeClaim(s) to clear...", flush=True)
        time.sleep(10)
    raise RuntimeError("Timed out waiting for GPU NodeClaims to reach 0 before next instance")


def collect_pod_spot_events(namespace: str, pod_uid: str) -> list[dict[str, str]]:
    """Collect InsufficientCapacityError events tied to the vLLM pod launch."""
    data = kubectl_json(
        ["get", "events", "-n", namespace, "--field-selector", f"involvedObject.uid={pod_uid}"],
        check=False,
    )
    out: list[dict[str, str]] = []
    for ev in data.get("items") or []:
        reason = ev.get("reason", "")
        msg = ev.get("message", "")
        if reason == "InsufficientCapacityError" or "InsufficientInstanceCapacity" in msg:
            ts = ev.get("lastTimestamp") or ev.get("eventTime") or utc_now_str()
            out.append({"timestamp_utc": str(ts), "event_type": "insufficient_capacity", "detail": msg})
    return out


def estimate_num_prompts(
    *,
    workload_name: str,
    load_mode: str,
    setting: dict[str, Any],
    fixed_num_prompts: int,
    target_duration_s: float | None,
    min_prompts: int,
    max_prompts: int,
    prev_measured_rps: float | None,
) -> int:
    """Return a deterministic prompt count shared identically across all 3 trials of a setting."""
    if target_duration_s is None or target_duration_s <= 0:
        return fixed_num_prompts
    if load_mode == "open_loop_poisson":
        est_rps = float(setting["request_rate_rps"])
    elif load_mode == "open_loop_ramp_up":
        est_rps = 0.5 * (float(setting["ramp_up_start_rps"]) + float(setting["ramp_up_end_rps"]))
    else:
        conc = int(setting["max_concurrency"])
        # Estimate RPS from previous concurrency (sub-linear scaling) or baseline single-stream RPS
        base_c1_rps = 0.95 if workload_name in {"short-chat", "shared-prefix"} else 0.45
        if prev_measured_rps is not None and prev_measured_rps > 0:
            est_rps = max(prev_measured_rps * 1.4, base_c1_rps * min(conc, 32))
        else:
            est_rps = base_c1_rps * min(conc, 32)
    raw = round(est_rps * target_duration_s)
    return max(min_prompts, min(max_prompts, raw))


def get_running_vllm_pod(namespace: str) -> dict[str, Any]:
    """Return the active Running (non-terminating) vLLM pod object."""
    pods = [
        p
        for p in kubectl_json(["get", "pods", "-n", namespace, "-l", "app.kubernetes.io/name=vllm"])["items"]
        if (p.get("status") or {}).get("phase") == "Running"
        and not (p.get("metadata") or {}).get("deletionTimestamp")
    ]
    if not pods:
        raise RuntimeError("No Running vLLM server pod found")
    return pods[0]


def inspect_running_vllm_target(
    *,
    namespace: str,
    expected_inst: str,
    region: str,
    model_id: str,
) -> dict[str, Any]:
    """Inspect active vLLM pod + node metadata (used on deploy and after Spot failover)."""
    pod = get_running_vllm_pod(namespace)
    vllm_pod = str(pod["metadata"]["name"])
    vllm_pod_uid = str(pod["metadata"]["uid"])
    node_name = str(pod["spec"]["nodeName"])
    node = kubectl_json(["get", "node", node_name])
    labels = node["metadata"]["labels"]
    az = str(labels["topology.kubernetes.io/zone"])
    cap_type = str(labels["karpenter.sh/capacity-type"])
    actual_inst = str(labels["node.kubernetes.io/instance-type"])
    if actual_inst != expected_inst:
        raise RuntimeError(f"Expected {expected_inst}, got {actual_inst}")

    ncs = kubectl_json(["get", "nodeclaims", "-l", "karpenter.sh/nodepool=gpu-spot"]).get("items") or []
    ami_id = next(
        (
            (nc.get("status") or {}).get("imageID")
            for nc in ncs
            if (nc.get("status") or {}).get("nodeName") == node_name
        ),
        None,
    )
    if not ami_id:
        iid = node["spec"]["providerID"].split("/")[-1]
        ami_id = run_cmd(
            [
                "aws",
                "ec2",
                "describe-instances",
                "--region",
                region,
                "--instance-ids",
                iid,
                "--query",
                "Reservations[0].Instances[0].ImageId",
                "--output",
                "text",
            ]
        ).strip()

    server_info = inspect_vllm_server(namespace, vllm_pod, model_id)
    return {
        "vllm_pod": vllm_pod,
        "vllm_pod_uid": vllm_pod_uid,
        "node_name": node_name,
        "az": az,
        "cap_type": cap_type,
        "ami_id": str(ami_id),
        "server_info": server_info,
    }


def restart_vllm_engine(namespace: str, node_name: str) -> tuple[str, str, str]:
    """Cleanly restart vLLM pod on the kept GPU node to reset KV/prefix caches and counters."""
    # Re-resolve live node in case Spot failover replaced the original node before restart.
    try:
        cur_pod = get_running_vllm_pod(namespace)
        live_node = str((cur_pod.get("spec") or {}).get("nodeName") or node_name)
    except RuntimeError:
        live_node = node_name
    run_cmd(["kubectl", "annotate", "node", live_node, "karpenter.sh/do-not-disrupt=true", "--overwrite"], check=False)
    run_cmd(["kubectl", "scale", "deployment/vllm", "-n", namespace, "--replicas=0"])
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        pods = kubectl_json(["get", "pods", "-n", namespace, "-l", "app.kubernetes.io/name=vllm"]).get("items") or []
        if not pods:
            break
        time.sleep(3)
    run_cmd(["kubectl", "scale", "deployment/vllm", "-n", namespace, "--replicas=1"])
    run_cmd(
        ["kubectl", "rollout", "status", "deployment/vllm", "-n", namespace, "--timeout=10m"],
        timeout=660,
    )
    pod = get_running_vllm_pod(namespace)
    return str(pod["metadata"]["name"]), str(pod["metadata"]["uid"]), str(pod["spec"]["nodeName"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Run vLLM serving benchmark harness (`make bench`).")
    parser.add_argument("--model", default="Qwen/Qwen2.5-1.5B-Instruct")
    parser.add_argument("--instances", default="g5.2xlarge,g6.2xlarge")
    parser.add_argument("--workloads", default="short-chat,long-context")
    parser.add_argument(
        "--load-mode",
        choices=["closed_loop", "open_loop_poisson", "open_loop_ramp_up"],
        default="closed_loop",
    )
    parser.add_argument("--concurrencies", default="1,4,16,32")
    parser.add_argument("--request-rates", default="4")
    parser.add_argument("--burstiness", type=float, default=1.0)
    parser.add_argument("--ramp-up-strategy", choices=["linear", "exponential"], default="linear")
    parser.add_argument("--ramp-up-start-rps", type=int, default=1)
    parser.add_argument("--ramp-up-end-rps", type=int, default=16)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--num-prompts", type=int, default=200)
    parser.add_argument(
        "--target-duration-s",
        type=float,
        default=None,
        help="Optional target steady-state duration (s) per trial to auto-size num_prompts per setting.",
    )
    parser.add_argument("--min-prompts", type=int, default=32)
    parser.add_argument("--max-prompts", type=int, default=4000)
    parser.add_argument(
        "--stop-when-goodput-falls",
        action="store_true",
        help="In closed-loop sweeps, stop ascending past c>=32 once median goodput drops or p95 SLA fails.",
    )
    parser.add_argument("--num-warmups", type=int, default=16)
    parser.add_argument("--base-seed", type=int, default=42)
    parser.add_argument("--namespace", default="inference")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--experiment-label", default=None)
    parser.add_argument(
        "--client-placement",
        choices=["system", "gpu-colocated"],
        default="system",
        help="Where to schedule bench-client pod (official benchmarks require 'system').",
    )
    parser.add_argument(
        "--client-image",
        default=SLIM_CLIENT_IMAGE,
        help="Digest-pinned client image (defaults to slim python:3.12-slim off-GPU client per METHOD.md).",
    )
    parser.add_argument(
        "--no-restart-between-cases",
        action="store_true",
        help="Skip clean vLLM engine restart between cases (allowed only for labeled experiments).",
    )
    parser.add_argument(
        "--force-restart-first",
        action="store_true",
        help="Force a clean vLLM engine restart even before the first case (use when reusing a warm GPU node).",
    )
    parser.add_argument("--image-repo", default=None, help="Optional override for vLLM container repo (same digest).")
    parser.add_argument("--uninstall-after", action="store_true", help="Uninstall vLLM after finishing all instances.")
    args = parser.parse_args()

    instances = [x.strip() for x in args.instances.split(",") if x.strip()]
    workloads = [x.strip() for x in args.workloads.split(",") if x.strip()]
    concurrencies = [int(x.strip()) for x in args.concurrencies.split(",") if x.strip()]
    request_rates = [float(x.strip()) for x in args.request_rates.split(",") if x.strip()]

    if args.experiment_label is None and args.trials < 3:
        raise ValueError("Official benchmark runs require --trials >= 3 (pass --experiment-label for smoke experiments).")
    if args.experiment_label is None and args.client_placement != "system":
        raise ValueError("Official benchmark runs require --client-placement=system per METHOD.md.")
    if args.experiment_label is None and args.no_restart_between_cases:
        raise ValueError("Official benchmark runs require engine restart between cases per METHOD.md.")
    for inst in instances:
        if inst not in INSTANCE_VALUES_FILES:
            raise ValueError(f"Unsupported instance {inst!r}; expected one of {sorted(INSTANCE_VALUES_FILES)}")

    for w in workloads:
        if w not in WORKLOAD_SPECS:
            raise ValueError(f"Unknown workload {w!r}; expected one of {sorted(WORKLOAD_SPECS)}")

    today = datetime.now(UTC).strftime("%Y-%m-%d")
    out_dir = Path(args.out_dir) if args.out_dir else (ROOT_DIR / "bench" / "results" / today)
    if not out_dir.is_absolute():
        out_dir = ROOT_DIR / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    repo_sha = git_commit_sha()
    kube_ver = get_kube_server_version()
    client_node_name = pick_system_client_node() if args.client_placement == "system" else None
    client_image = args.client_image
    use_slim_client = "vllm-openai" not in client_image
    if args.image_repo and not use_slim_client:
        digest = VLLM_IMAGE.split("@", 1)[1]
        client_image = f"{args.image_repo}:v{VLLM_VERSION}@{digest}"

    for inst_idx, inst in enumerate(instances):
        if inst_idx > 0:
            wait_for_zero_gpu_nodeclaims()
        values_file = CHART_DIR / INSTANCE_VALUES_FILES[inst]
        print(f"\n=== Deploying vLLM on {inst} ({args.model}) ===", flush=True)
        helm_cmd = [
            "helm",
            "upgrade",
            "--install",
            "vllm",
            str(CHART_DIR),
            "--namespace",
            args.namespace,
            "--create-namespace",
            "-f",
            str(values_file),
            "--set",
            f"model.id={args.model}",
            "--wait",
            "--timeout",
            "18m",
        ]
        if args.image_repo:
            helm_cmd.extend(["--set", f"image.repository={args.image_repo}"])
        run_cmd(helm_cmd, timeout=1200)

        target = inspect_running_vllm_target(
            namespace=args.namespace,
            expected_inst=inst,
            region=args.region,
            model_id=args.model,
        )
        vllm_pod = target["vllm_pod"]
        vllm_pod_uid = target["vllm_pod_uid"]
        node_name = target["node_name"]
        az = target["az"]
        cap_type = target["cap_type"]
        ami_id = target["ami_id"]
        server_info = target["server_info"]
        launch_spot_events = collect_pod_spot_events(args.namespace, vllm_pod_uid)
        on_demand_price = fetch_live_on_demand_price(args.region, inst)
        base_url = f"http://vllm.{args.namespace}.svc.cluster.local:8000"

        load_settings: list[dict[str, Any]]
        if args.load_mode == "closed_loop":
            load_settings = [{"tag": f"c{c}", "max_concurrency": c} for c in concurrencies]
        elif args.load_mode == "open_loop_poisson":
            load_settings = [
                {"tag": f"r{str(r).replace('.', 'p')}", "request_rate_rps": r, "burstiness": args.burstiness}
                for r in request_rates
            ]
        else:
            load_settings = [
                {
                    "tag": f"ramp-{args.ramp_up_start_rps}to{args.ramp_up_end_rps}",
                    "ramp_up_strategy": args.ramp_up_strategy,
                    "ramp_up_start_rps": args.ramp_up_start_rps,
                    "ramp_up_end_rps": args.ramp_up_end_rps,
                    "burstiness": args.burstiness,
                }
            ]

        case_idx = 0
        pinned_node_for_restarts: str | None = None
        if use_slim_client:
            sync_slim_client_configmap(args.namespace)
        try:
            for w_name in workloads:
                w_spec = WORKLOAD_SPECS[w_name]
                prev_measured_rps: float | None = None
                prev_median_goodput: float | None = None
                for setting in load_settings:
                    restarted_before_case = case_idx == 0
                    if (case_idx > 0 or args.force_restart_first) and not args.no_restart_between_cases:
                        print(f"--> Restarting vLLM engine cleanly before {w_name}/{setting['tag']}...", flush=True)
                        vllm_pod, vllm_pod_uid, node_name = restart_vllm_engine(args.namespace, node_name)
                        pinned_node_for_restarts = node_name
                        target = inspect_running_vllm_target(
                            namespace=args.namespace,
                            expected_inst=inst,
                            region=args.region,
                            model_id=args.model,
                        )
                        az = target["az"]
                        cap_type = target["cap_type"]
                        ami_id = target["ami_id"]
                        server_info = target["server_info"]
                        restarted_before_case = True
                    case_idx += 1

                    case_num_prompts = estimate_num_prompts(
                        workload_name=w_name,
                        load_mode=args.load_mode,
                        setting=setting,
                        fixed_num_prompts=args.num_prompts,
                        target_duration_s=args.target_duration_s,
                        min_prompts=args.min_prompts,
                        max_prompts=args.max_prompts,
                        prev_measured_rps=prev_measured_rps,
                    )
                    trial_rps_vals: list[float] = []
                    trial_goodput_vals: list[float] = []
                    trial_sla_passed: list[bool] = []

                    for trial in range(1, args.trials + 1):
                        seed = args.base_seed + (trial - 1)
                        started_utc = utc_now_str()
                        t_trial_start = time.monotonic()
                        spot_start = fetch_live_spot_price(args.region, inst, az)
                        short_inst = inst.replace(".2xlarge", "2xl").replace(".xlarge", "xl")
                        ts_tag = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
                        run_id = f"{ts_tag}-{short_inst}-{w_name}-{setting['tag']}-t{trial}"
                        argv = build_bench_argv(
                            base_url=base_url,
                            model_id=args.model,
                            workload_spec=w_spec,
                            load_mode=args.load_mode,
                            max_concurrency=setting.get("max_concurrency"),
                            request_rate_rps=setting.get("request_rate_rps"),
                            burstiness=setting.get("burstiness"),
                            ramp_up_strategy=setting.get("ramp_up_strategy"),
                            ramp_up_start_rps=setting.get("ramp_up_start_rps"),
                            ramp_up_end_rps=setting.get("ramp_up_end_rps"),
                            num_prompts=case_num_prompts,
                            num_warmups=args.num_warmups,
                            seed=seed,
                            use_slim_client=use_slim_client,
                        )
                        print(
                            f"--> Running {run_id} (prompts={case_num_prompts}, warmups={args.num_warmups})...",
                            flush=True,
                        )
                        client_pod = f"bench-{short_inst}-{w_name[:4]}-{setting['tag']}-t{trial}".lower()
                        if args.client_placement == "gpu-colocated":
                            pod_client_node = node_name
                            pod_client_sel = {"workload": "gpu-inference"}
                            pod_client_tols: list[dict[str, Any]] | None = [
                                {"key": "nvidia.com/gpu", "operator": "Exists", "effect": "NoSchedule"}
                            ]
                        else:
                            pod_client_node = client_node_name
                            pod_client_sel = {"workload": "system"}
                            pod_client_tols = None

                        ice_events = launch_spot_events if (case_idx == 1 and trial == 1) else []
                        try:
                            raw_metrics, client_ver = run_bench_client_pod(
                                namespace=args.namespace,
                                pod_name=client_pod,
                                client_image=client_image,
                                bench_argv=argv,
                                use_slim_client=use_slim_client,
                                client_node_name=pod_client_node,
                                client_node_selector=pod_client_sel,
                                client_tolerations=pod_client_tols,
                            )
                        except RuntimeError as exc:
                            ended_utc = utc_now_str()
                            spot_end = fetch_live_spot_price(args.region, inst, az)
                            elapsed_min = round((time.monotonic() - t_trial_start) / 60.0, 2)
                            pod_after = kubectl_json(["get", "pod", vllm_pod, "-n", args.namespace], check=False)
                            is_interrupted = not pod_after or (pod_after.get("status") or {}).get("reason") in {
                                "Evicted",
                                "NodeLost",
                                "Preempted",
                            }
                            fail_events = list(ice_events)
                            if is_interrupted:
                                fail_events.append(
                                    {
                                        "timestamp_utc": ended_utc,
                                        "event_type": "spot_interruption",
                                        "detail": str(exc)[:300],
                                    }
                                )
                            fail_rec: dict[str, Any] = {
                                "schema_version": "1.0.0",
                                "run_id": run_id,
                                "outcome": "interrupted" if is_interrupted else "failed",
                                "failure_reason": str(exc)[:500],
                                "rerun_of": None,
                                "superseded_by": None,
                                "experiment_label": args.experiment_label,
                                "provenance": {
                                    "region": args.region,
                                    "availability_zone": az,
                                    "instance_type": inst,
                                    "capacity_type": cap_type,
                                    "ami_id": ami_id,
                                    "kubernetes_version": kube_ver,
                                    "karpenter_version": KARPENTER_VERSION,
                                    "gpu_name": server_info["gpu_name"],
                                    "gpu_driver_version": server_info["gpu_driver_version"],
                                    "image_digest": VLLM_IMAGE,
                                    "client_image_digest": args.client_image or VLLM_IMAGE,
                                    "client_placement": args.client_placement,
                                    "chart_version": CHART_VERSION,
                                    "model_id": args.model,
                                    "model_revision": server_info["model_revision"],
                                    "repo_commit_sha": repo_sha,
                                    "command_line": argv,
                                    "started_at_utc": started_utc,
                                    "ended_at_utc": ended_utc,
                                },
                                "engine": {
                                    "vllm_server_version": server_info["vllm_server_version"],
                                    "vllm_client_version": VLLM_VERSION,
                                    "max_num_seqs": server_info["max_num_seqs"],
                                    "max_num_batched_tokens": server_info["max_num_batched_tokens"],
                                    "gpu_memory_utilization": server_info["gpu_memory_utilization"],
                                    "max_model_len": server_info["max_model_len"],
                                    "dtype": server_info["dtype"],
                                    "enable_prefix_caching": server_info["enable_prefix_caching"],
                                    "engine_restarted_before_case": restarted_before_case,
                                    "kv_cache_size_tokens": server_info["kv_cache_size_tokens"],
                                    "kv_cache_max_concurrency": server_info["kv_cache_max_concurrency"],
                                    "kv_cache_startup_log_line": server_info["kv_cache_startup_log_line"],
                                },
                                "workload": {
                                    "name": w_spec["name"],
                                    "dataset_name": w_spec["dataset_name"],
                                    "input_tokens": w_spec["input_tokens"],
                                    "prefix_tokens": w_spec["prefix_tokens"],
                                    "suffix_tokens": w_spec["suffix_tokens"],
                                    "num_prefixes": w_spec["num_prefixes"],
                                    "output_tokens": w_spec["output_tokens"],
                                    "load_mode": args.load_mode,
                                    "max_concurrency": setting.get("max_concurrency"),
                                    "request_rate_rps": setting.get("request_rate_rps"),
                                    "burstiness": setting.get("burstiness"),
                                    "ramp_up_strategy": setting.get("ramp_up_strategy"),
                                    "ramp_up_start_rps": setting.get("ramp_up_start_rps"),
                                    "ramp_up_end_rps": setting.get("ramp_up_end_rps"),
                                    "num_prompts": case_num_prompts,
                                    "num_warmups": args.num_warmups,
                                    "seed": seed,
                                    "ignore_eos": True,
                                    "trial_index": trial,
                                    "trial_count": args.trials,
                                    "goodput_targets_ms": w_spec["goodput_targets_ms"],
                                },
                                "prices": {
                                    "currency": "USD",
                                    "spot_price_start_usd_hr": spot_start,
                                    "spot_price_end_usd_hr": spot_end,
                                    "spot_price_source": "aws ec2 describe-spot-price-history",
                                    "on_demand_price_usd_hr": on_demand_price,
                                    "on_demand_price_source": "aws pricing get-products",
                                    "retrieved_at_utc": ended_utc,
                                },
                                "spot_events": {
                                    "interruptions": 1 if is_interrupted else 0,
                                    "insufficient_capacity_failures": len(ice_events),
                                    "minutes_of_work_redone": elapsed_min if is_interrupted else 0.0,
                                    "events": fail_events,
                                },
                                "metrics": None,
                                "sla_evaluation": {
                                    "meets_p95_ttft": False,
                                    "meets_p95_tpot": False,
                                    "meets_all_p95_targets": False,
                                },
                            }
                            validate_result(fail_rec)
                            fail_path = out_dir / f"{run_id}.json"
                            fail_path.write_text(json.dumps(fail_rec, indent=2) + "\n", encoding="utf-8")
                            print(f"    Recorded {fail_rec['outcome']} run -> {fail_path.relative_to(ROOT_DIR)}", flush=True)
                            raise

                        ended_utc = utc_now_str()
                        spot_end = fetch_live_spot_price(args.region, inst, az)
                        metrics = map_vllm_metrics(raw_metrics)
                        targets = w_spec["goodput_targets_ms"]
                        meets_ttft = metrics["ttft_ms"]["p95"] <= targets["ttft"]
                        meets_tpot = metrics["tpot_ms"]["p95"] <= targets["tpot"]

                        # Detect mid-trial Spot interruption / node replacement even if client recovered on new pod.
                        pod_changed = False
                        try:
                            cur_pod = get_running_vllm_pod(args.namespace)
                            cur_uid = str(cur_pod["metadata"]["uid"])
                            cur_node = str((cur_pod.get("spec") or {}).get("nodeName") or "")
                            pod_changed = cur_uid != vllm_pod_uid or cur_node != node_name
                        except RuntimeError:
                            pod_changed = True

                        trial_outcome = "ok"
                        trial_failure_reason: str | None = None
                        trial_spot_events = list(ice_events)
                        trial_interruptions = 0
                        trial_redone_min = 0.0
                        if pod_changed:
                            trial_outcome = "interrupted"
                            trial_interruptions = 1
                            trial_redone_min = round((time.monotonic() - t_trial_start) / 60.0, 2)
                            trial_failure_reason = (
                                f"vLLM pod/node replaced mid-trial (previous pod={vllm_pod} node={node_name}; "
                                f"failed_requests={metrics['failed']})."
                            )
                            trial_spot_events.append(
                                {
                                    "timestamp_utc": ended_utc,
                                    "event_type": "spot_interruption",
                                    "detail": trial_failure_reason,
                                }
                            )
                        elif metrics["failed"] > 0:
                            trial_outcome = "failed"
                            trial_failure_reason = (
                                f"{metrics['failed']} of {metrics['completed'] + metrics['failed']} requests failed."
                            )

                        meets_all = trial_outcome == "ok" and meets_ttft and meets_tpot
                        if trial_outcome == "ok":
                            trial_rps_vals.append(metrics["request_throughput_rps"])
                            trial_goodput_vals.append(metrics["request_goodput_rps"])
                            trial_sla_passed.append(meets_all)

                        record: dict[str, Any] = {
                            "schema_version": "1.0.0",
                            "run_id": run_id,
                            "outcome": trial_outcome,
                            "failure_reason": trial_failure_reason,
                            "rerun_of": None,
                            "superseded_by": None,
                            "experiment_label": args.experiment_label,
                            "provenance": {
                                "region": args.region,
                                "availability_zone": az,
                                "instance_type": inst,
                                "capacity_type": cap_type,
                                "ami_id": ami_id,
                                "kubernetes_version": kube_ver,
                                "karpenter_version": KARPENTER_VERSION,
                                "gpu_name": server_info["gpu_name"],
                                "gpu_driver_version": server_info["gpu_driver_version"],
                                "image_digest": VLLM_IMAGE,
                                "client_image_digest": args.client_image or VLLM_IMAGE,
                                "client_placement": args.client_placement,
                                "chart_version": CHART_VERSION,
                                "model_id": args.model,
                                "model_revision": server_info["model_revision"],
                                "repo_commit_sha": repo_sha,
                                "command_line": argv,
                                "started_at_utc": started_utc,
                                "ended_at_utc": ended_utc,
                            },
                            "engine": {
                                "vllm_server_version": server_info["vllm_server_version"],
                                "vllm_client_version": client_ver,
                                "max_num_seqs": server_info["max_num_seqs"],
                                "max_num_batched_tokens": server_info["max_num_batched_tokens"],
                                "gpu_memory_utilization": server_info["gpu_memory_utilization"],
                                "max_model_len": server_info["max_model_len"],
                                "dtype": server_info["dtype"],
                                "enable_prefix_caching": server_info["enable_prefix_caching"],
                                "engine_restarted_before_case": restarted_before_case,
                                "kv_cache_size_tokens": server_info["kv_cache_size_tokens"],
                                "kv_cache_max_concurrency": server_info["kv_cache_max_concurrency"],
                                "kv_cache_startup_log_line": server_info["kv_cache_startup_log_line"],
                            },
                            "workload": {
                                "name": w_spec["name"],
                                "dataset_name": w_spec["dataset_name"],
                                "input_tokens": w_spec["input_tokens"],
                                "prefix_tokens": w_spec["prefix_tokens"],
                                "suffix_tokens": w_spec["suffix_tokens"],
                                "num_prefixes": w_spec["num_prefixes"],
                                "output_tokens": w_spec["output_tokens"],
                                "load_mode": args.load_mode,
                                "max_concurrency": setting.get("max_concurrency"),
                                "request_rate_rps": setting.get("request_rate_rps"),
                                "burstiness": setting.get("burstiness"),
                                "ramp_up_strategy": setting.get("ramp_up_strategy"),
                                "ramp_up_start_rps": setting.get("ramp_up_start_rps"),
                                "ramp_up_end_rps": setting.get("ramp_up_end_rps"),
                                "num_prompts": case_num_prompts,
                                "num_warmups": args.num_warmups,
                                "seed": seed,
                                "ignore_eos": True,
                                "trial_index": trial,
                                "trial_count": args.trials,
                                "goodput_targets_ms": targets,
                            },
                            "prices": {
                                "currency": "USD",
                                "spot_price_start_usd_hr": spot_start,
                                "spot_price_end_usd_hr": spot_end,
                                "spot_price_source": "aws ec2 describe-spot-price-history",
                                "on_demand_price_usd_hr": on_demand_price,
                                "on_demand_price_source": "aws pricing get-products",
                                "retrieved_at_utc": ended_utc,
                            },
                            "spot_events": {
                                "interruptions": trial_interruptions,
                                "insufficient_capacity_failures": len(ice_events),
                                "minutes_of_work_redone": trial_redone_min,
                                "events": trial_spot_events,
                            },
                            "metrics": metrics,
                            "sla_evaluation": {
                                "meets_p95_ttft": meets_ttft,
                                "meets_p95_tpot": meets_tpot,
                                "meets_all_p95_targets": meets_all,
                            },
                        }
                        validate_result(record)
                        out_path = out_dir / f"{run_id}.json"
                        out_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
                        print(
                            f"    Saved {out_path.relative_to(ROOT_DIR)} | outcome={trial_outcome} | "
                            f"out_tok/s={metrics['output_throughput_tok_s']:.1f} | "
                            f"goodput={metrics['request_goodput_rps']:.2f} rps | "
                            f"p95_ttft={metrics['ttft_ms']['p95']:.1f}ms | "
                            f"p95_tpot={metrics['tpot_ms']['p95']:.1f}ms",
                            flush=True,
                        )
                        if pod_changed:
                            print("--> Refreshing vLLM target after mid-trial failover...", flush=True)
                            run_cmd(
                                ["kubectl", "rollout", "status", "deployment/vllm", "-n", args.namespace, "--timeout=12m"],
                                timeout=750,
                            )
                            target = inspect_running_vllm_target(
                                namespace=args.namespace,
                                expected_inst=inst,
                                region=args.region,
                                model_id=args.model,
                            )
                            vllm_pod = target["vllm_pod"]
                            vllm_pod_uid = target["vllm_pod_uid"]
                            node_name = target["node_name"]
                            az = target["az"]
                            cap_type = target["cap_type"]
                            ami_id = target["ami_id"]
                            server_info = target["server_info"]

                    if trial_rps_vals:
                        prev_measured_rps = float(statistics.median(trial_rps_vals))
                    if trial_goodput_vals and args.load_mode == "closed_loop":
                        cur_med_goodput = float(statistics.median(trial_goodput_vals))
                        conc_val = int(setting["max_concurrency"])
                        if (
                            args.stop_when_goodput_falls
                            and conc_val >= 32
                            and (
                                (prev_median_goodput is not None and cur_med_goodput < prev_median_goodput)
                                or not any(trial_sla_passed)
                            )
                        ):
                            print(
                                f"--> Stopping {w_name} concurrency sweep at c={conc_val} "
                                f"(median goodput={cur_med_goodput:.2f} rps, sla_pass={any(trial_sla_passed)}).",
                                flush=True,
                            )
                            break
                        prev_median_goodput = cur_med_goodput
        finally:
            if use_slim_client:
                delete_slim_client_configmap(args.namespace)
            if pinned_node_for_restarts:
                run_cmd(
                    ["kubectl", "annotate", "node", pinned_node_for_restarts, "karpenter.sh/do-not-disrupt-"],
                    check=False,
                )

        if args.uninstall_after or (inst_idx + 1 < len(instances)):
            print(f"--> Uninstalling vLLM after finishing {inst}...", flush=True)
            run_cmd(["helm", "uninstall", "vllm", "-n", args.namespace, "--wait", "--timeout", "3m"], check=False)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
