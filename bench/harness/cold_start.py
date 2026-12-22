#!/usr/bin/env python3
"""Milestone 2.1 cold-start measurement harness (`make cold-start`).

Runs 3 fresh-node trials followed by 3 warm-node trials (node kept via
karpenter.sh/do-not-disrupt=true; container image cached; HF weights and
torch.compile cache remain cold in ephemeral container overlay).

All timestamps are collected strictly from Kubernetes API objects, Events,
and `kubectl logs --timestamps` (never from a local wall-clock stopwatch).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from cold_start_parser import (
    compute_durations,
    extract_condition_time,
    extract_event_timestamp,
    extract_probe_settings,
    format_rfc3339,
    parse_pulled_event_message,
    parse_vllm_logs,
    render_cold_start_markdown,
    validate_cold_start_result,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
CHART_DIR = ROOT_DIR / "platform" / "charts" / "vllm"
CLIENT_IMAGE = (
    "python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14"
)
KARPENTER_VERSION = "1.15.4"
CHART_VERSION = "0.1.0"
VLLM_VERSION = "0.35.0"
MODEL_ID = "Qwen/Qwen2.5-1.5B-Instruct"

STREAM_TTFT_SCRIPT = r"""
import json, time, urllib.request
from datetime import datetime, timezone

url = "http://vllm.inference.svc.cluster.local:8000/v1/chat/completions"
payload = json.dumps({
    "model": "Qwen/Qwen2.5-1.5B-Instruct",
    "messages": [{"role": "user", "content": "Reply in one short sentence: what is Kubernetes?"}],
    "max_tokens": 32,
    "temperature": 0,
    "stream": True,
}).encode("utf-8")
req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})

sent_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
t0 = time.perf_counter()
first_tok_utc = None
ttft_ms = None
chunks = 0
http_status = None

with urllib.request.urlopen(req, timeout=120) as resp:
    http_status = resp.status
    for raw in resp:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line.startswith("data:"):
            continue
        data_str = line[5:].strip()
        if data_str == "[DONE]":
            break
        try:
            obj = json.loads(data_str)
        except json.JSONDecodeError:
            continue
        choices = obj.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        content = delta.get("content")
        if content:
            if ttft_ms is None:
                ttft_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                first_tok_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            chunks += 1

e2el_ms = round((time.perf_counter() - t0) * 1000.0, 3)
print(json.dumps({
    "sent_utc": sent_utc,
    "first_token_utc": first_tok_utc,
    "ttft_ms": ttft_ms,
    "e2el_ms": e2el_ms,
    "http_status": http_status,
    "completion_tokens": chunks,
    "model": "Qwen/Qwen2.5-1.5B-Instruct",
}))
""".strip()


def run_cmd(args: list[str], *, check: bool = True, timeout: int = 120) -> str:
    res = subprocess.run(
        args,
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


def git_commit_sha() -> str:
    return run_cmd(["git", "-C", str(ROOT_DIR), "rev-parse", "HEAD"]).strip()


def get_kube_server_version() -> str:
    data = kubectl_json(["version"])
    return str((data.get("serverVersion") or {}).get("gitVersion", "unknown"))


def fetch_live_spot_price(region: str, instance_type: str, az: str | None) -> float | None:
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
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0 or not res.stdout.strip():
        return None
    items = json.loads(res.stdout).get("SpotPriceHistory") or []
    if not items:
        return None
    latest = max(items, key=lambda x: x["Timestamp"])
    return float(latest["SpotPrice"])


def fetch_live_on_demand_price(region: str, instance_type: str) -> float | None:
    location_map = {
        "us-east-1": "US East (N. Virginia)",
        "us-east-2": "US East (Ohio)",
        "us-west-2": "US West (Oregon)",
    }
    loc = location_map.get(region)
    if not loc:
        return None
    cmd = [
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
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0 or not res.stdout.strip() or res.stdout.strip() == "None":
        return None
    product = json.loads(res.stdout)
    terms = next(iter(product["terms"]["OnDemand"].values()))
    dim = next(iter(terms["priceDimensions"].values()))
    return float(dim["pricePerUnit"]["USD"])


def get_vllm_pods(namespace: str) -> list[dict[str, Any]]:
    data = kubectl_json(["get", "pods", "-n", namespace, "-l", "app.kubernetes.io/name=vllm"])
    return data.get("items") or []


def wait_for_zero_vllm_pods(namespace: str, timeout_s: int = 300) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        pods = get_vllm_pods(namespace)
        if not pods:
            return
        time.sleep(3)
    raise TimeoutError(f"vLLM pod(s) still present in namespace {namespace} after {timeout_s}s")


def wait_for_zero_gpu_nodes(region: str, prev_instance_id: str | None, timeout_s: int = 900) -> None:
    """Wait until NO NodeClaims AND NO active GPU EC2 instance remain (Item 5)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        ncs = (kubectl_json(["get", "nodeclaims", "-l", "karpenter.sh/nodepool=gpu-spot"]).get("items") or [])
        nodes = (kubectl_json(["get", "nodes", "-l", "workload=gpu-inference"]).get("items") or [])
        ec2_gone = True
        if prev_instance_id:
            state = run_cmd(
                [
                    "aws",
                    "ec2",
                    "describe-instances",
                    "--region",
                    region,
                    "--instance-ids",
                    prev_instance_id,
                    "--query",
                    "Reservations[0].Instances[0].State.Name",
                    "--output",
                    "text",
                ],
                check=False,
            ).strip()
            ec2_gone = state == "terminated"
        if not ncs and not nodes and ec2_gone:
            return
        print(
            f"    waiting for previous GPU node termination "
            f"(nodeclaims={len(ncs)}, nodes={len(nodes)}, prev_ec2_terminated={ec2_gone})...",
            flush=True,
        )
        time.sleep(10)
    raise TimeoutError(f"Previous GPU node did not fully terminate within {timeout_s}s")


def inspect_pod_gpu_and_model_cache(namespace: str, pod_name: str, model_id: str) -> dict[str, Any]:
    """Read GPU name/driver and exact HF snapshot revision + size in bytes from the running pod."""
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
        ],
        check=False,
    ).strip()
    gpu_name, gpu_driver = None, None
    if gpu_out and "," in gpu_out:
        parts = [p.strip() for p in gpu_out.splitlines()[0].split(",", 1)]
        gpu_name, gpu_driver = parts[0], parts[1]

    py_probe = f"""
import json, os
model_dir = "models--" + {model_id!r}.replace("/", "--")
base = os.path.join("/root/.cache/huggingface/hub", model_dir)
rev = None
ref_file = os.path.join(base, "refs", "main")
if os.path.exists(ref_file):
    rev = open(ref_file, encoding="utf-8").read().strip()
size_bytes = None
if rev:
    snap = os.path.join(base, "snapshots", rev)
    if os.path.isdir(snap):
        total = 0
        for root, _, files in os.walk(snap):
            for f in files:
                p = os.path.join(root, f)
                if os.path.exists(p):
                    total += os.path.getsize(os.path.realpath(p))
        size_bytes = total
print(json.dumps({{"model_revision": rev, "model_size_bytes": size_bytes}}))
""".strip()
    cache_out = run_cmd(
        ["kubectl", "exec", "-n", namespace, pod_name, "--", "python3", "-c", py_probe],
        check=False,
    ).strip()
    cache_info = json.loads(cache_out) if cache_out.startswith("{") else {}
    return {
        "gpu_name": gpu_name,
        "gpu_driver_version": gpu_driver,
        "model_revision": cache_info.get("model_revision"),
        "model_size_bytes": cache_info.get("model_size_bytes"),
    }


def lookup_image_size_on_node(node_obj: dict[str, Any], image_digest: str) -> int | None:
    sha = image_digest.split("@", 1)[-1] if "@" in image_digest else image_digest
    for img in (node_obj.get("status") or {}).get("images") or []:
        names = img.get("names") or []
        if any(sha in n for n in names):
            size = img.get("sizeBytes")
            if isinstance(size, int):
                return size
    return None


def measure_first_request_ttft(namespace: str, run_id: str) -> dict[str, Any]:
    """Run a streaming /v1/chat/completions client pod on system nodes right after Pod Ready."""
    pod_name = f"ttft-probe-{int(time.time())}-{os.getpid()}-{run_id[-6:].lower().replace('_', '-')}"
    pod_name = "".join(c if c.isalnum() or c == "-" else "-" for c in pod_name).strip("-")
    run_cmd(["kubectl", "delete", "pod", pod_name, "-n", namespace, "--ignore-not-found", "--wait=true"], check=False)
    out = run_cmd(
        [
            "kubectl",
            "run",
            pod_name,
            "-n",
            namespace,
            "--rm",
            "-i",
            "--restart=Never",
            f"--image={CLIENT_IMAGE}",
            '--overrides={"spec":{"nodeSelector":{"workload":"system"}}}',
            "--",
            "python3",
            "-c",
            STREAM_TTFT_SCRIPT,
        ],
        timeout=180,
    )
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            return json.loads(line)
    raise RuntimeError(f"Could not parse JSON from first-request TTFT client output:\n{out}")


def collect_pod_events(namespace: str, pod_uid: str) -> list[dict[str, Any]]:
    data = kubectl_json(
        [
            "get",
            "events",
            "-n",
            namespace,
            f"--field-selector=involvedObject.uid={pod_uid}",
        ]
    )
    return data.get("items") or []


def execute_single_run(
    *,
    scenario: str,
    run_index: int,
    region: str,
    namespace: str,
    instance_type: str,
    spot_timeout_s: int,
    out_dir: Path,
    repo_sha: str,
    kube_version: str,
    on_demand_price: float | None,
    first_deploy: bool,
    image_repo_override: str | None = None,
    recorded_image_digest: str | None = None,
    experiment_label: str | None = None,
) -> tuple[dict[str, Any], str | None, str | None]:
    """Run one fresh-node or warm-node cold-start trial and write validated raw JSON.

    Returns (result_dict, node_name, instance_id).
    """
    started_tag = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    short_inst = instance_type.replace(".xlarge", "xl")
    run_id = f"{started_tag}-{short_inst}-{scenario}-r{run_index}"
    print(f"\n=== [{scenario} #{run_index}] Starting {run_id} ===", flush=True)

    values_file = CHART_DIR / (
        "values-g5xl.yaml" if instance_type == "g5.xlarge" else "values-g6xl.yaml"
    )
    if first_deploy:
        helm_cmd = [
            "helm",
            "upgrade",
            "--install",
            "vllm",
            str(CHART_DIR),
            "--namespace",
            namespace,
            "--create-namespace",
            "-f",
            str(values_file),
            "--set",
            "replicaCount=1",
        ]
        if image_repo_override:
            helm_cmd.extend(["--set", f"image.repository={image_repo_override}"])
        run_cmd(helm_cmd, timeout=120)
    else:
        run_cmd(
            ["kubectl", "scale", "deployment/vllm", "-n", namespace, "--replicas=1"],
            timeout=60,
        )

    # Wait for the new Pod object to exist
    pod_obj: dict[str, Any] | None = None
    pod_wait_deadline = time.monotonic() + 60
    while time.monotonic() < pod_wait_deadline:
        pods = [p for p in get_vllm_pods(namespace) if not p["metadata"].get("deletionTimestamp")]
        if pods:
            pod_obj = pods[0]
            break
        time.sleep(2)
    if pod_obj is None:
        raise RuntimeError("Deployment scaled to 1 but no vLLM Pod was created within 60s")

    pod_name = pod_obj["metadata"]["name"]
    pod_uid = pod_obj["metadata"]["uid"]
    pod_created = pod_obj["metadata"]["creationTimestamp"]
    container_spec = (pod_obj["spec"]["containers"] or [{}])[0]
    raw_image_digest = str(container_spec.get("image", ""))
    image_digest = recorded_image_digest or raw_image_digest
    probes = extract_probe_settings(container_spec)

    # Monitor scheduling / node launch with 20-minute spot stop rule (Item 6)
    schedule_deadline = time.monotonic() + spot_timeout_s
    seen_insufficient_events: dict[str, dict[str, str]] = {}
    node_name: str | None = None

    while time.monotonic() < schedule_deadline:
        pod_obj = kubectl_json(["get", "pod", pod_name, "-n", namespace])
        node_name = (pod_obj.get("spec") or {}).get("nodeName")
        events = collect_pod_events(namespace, pod_uid)
        for ev in events:
            reason = ev.get("reason", "")
            msg = ev.get("message", "")
            if reason == "InsufficientCapacityError" or "InsufficientInstanceCapacity" in msg:
                ev_uid = (ev.get("metadata") or {}).get("uid") or f"{reason}:{msg}"
                if ev_uid not in seen_insufficient_events:
                    seen_insufficient_events[ev_uid] = {
                        "timestamp_utc": extract_event_timestamp(ev)
                        or format_rfc3339(datetime.now(UTC))
                        or "",
                        "event_type": "insufficient_capacity",
                        "detail": msg,
                    }
        if node_name:
            print(f"    Pod {pod_name} scheduled on node {node_name}", flush=True)
            break
        time.sleep(5)

    spot_events_list = list(seen_insufficient_events.values())

    if not node_name:
        # Stop rule triggered (Item 6): record failed run JSON cleanly
        elapsed_min = round(spot_timeout_s / 60.0, 2)
        failure_msg = (
            f"Spot/capacity launch timed out after {elapsed_min} min waiting for {instance_type} "
            f"({len(spot_events_list)} InsufficientCapacityError event(s))."
        )
        print(f"    STOP RULE: {failure_msg}", flush=True)
        record = {
            "schema_version": "1.0.0",
            "run_id": run_id,
            "scenario": scenario,
            "run_index": run_index,
            "outcome": "failed",
            "failure_reason": failure_msg,
            "experiment_label": experiment_label,
            "provenance": {
                "region": region,
                "availability_zone": None,
                "instance_type": instance_type,
                "capacity_type": None,
                "ami_id": None,
                "kubernetes_version": kube_version,
                "karpenter_version": KARPENTER_VERSION,
                "gpu_name": None,
                "gpu_driver_version": None,
                "node_name": None,
                "instance_id": None,
                "nodeclaim_name": None,
                "repo_commit_sha": repo_sha,
            },
            "prices": {
                "currency": "USD",
                "spot_price_start_usd_hr": fetch_live_spot_price(region, instance_type, None),
                "spot_price_source": "aws ec2 describe-spot-price-history",
                "on_demand_price_usd_hr": on_demand_price,
                "on_demand_price_source": "aws pricing get-products",
                "retrieved_at_utc": format_rfc3339(datetime.now(UTC)),
            },
            "artifact": {
                "image_digest": image_digest,
                "image_size_bytes": None,
                "model_id": MODEL_ID,
                "model_revision": None,
                "model_size_bytes": None,
                "model_checkpoint_size_gib": None,
                "chart_version": CHART_VERSION,
                "vllm_version": VLLM_VERSION,
                "compile_cache": "cold",
                "weights_cache": "cold",
                "probes": probes,
            },
            "timestamps_utc": {
                k: (pod_created if k == "pod_created" else None)
                for k in (
                    "pod_created",
                    "nodeclaim_created",
                    "nodeclaim_launched",
                    "nodeclaim_registered",
                    "nodeclaim_initialized",
                    "node_ready",
                    "pod_scheduled",
                    "image_pulling",
                    "image_pulled",
                    "container_created",
                    "container_started",
                    "weights_download_start",
                    "weights_download_end",
                    "weights_loaded",
                    "torch_compile_start",
                    "torch_compile_end",
                    "engine_init_done",
                    "application_startup_complete",
                    "pod_ready",
                    "first_request_sent",
                    "first_request_first_token",
                )
            },
            "durations_s": {
                k: None
                for k in (
                    "gap_pod_created_to_nodeclaim_s",
                    "node_ready_s",
                    "gap_node_ready_to_pod_scheduled_s",
                    "gap_pod_created_to_pod_scheduled_s",
                    "image_pull_s",
                    "kubelet_image_pull_s",
                    "gap_image_pulled_to_container_created_s",
                    "gap_container_created_to_started_s",
                    "weights_download_s",
                    "weights_load_s",
                    "weights_download_to_loaded_s",
                    "torch_compile_s",
                    "engine_init_s",
                    "engine_ready_s",
                    "startup_complete_to_pod_ready_s",
                    "total_pod_created_to_ready_s",
                )
            },
            "first_request": None,
            "spot_events": {
                "interruptions": 0,
                "insufficient_capacity_failures": len(spot_events_list),
                "minutes_of_work_redone": elapsed_min,
                "events": spot_events_list,
            },
        }
        validate_cold_start_result(record)
        out_path = out_dir / f"{run_id}.json"
        out_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        return record, None, None

    # Fetch Node & NodeClaim metadata
    node_obj = kubectl_json(["get", "node", node_name])
    labels = (node_obj.get("metadata") or {}).get("labels") or {}
    az = labels.get("topology.kubernetes.io/zone")
    cap_type = labels.get("karpenter.sh/capacity-type")
    provider_id = str((node_obj.get("spec") or {}).get("providerID", ""))
    instance_id = provider_id.split("/")[-1] if "/" in provider_id else None

    nc_obj: dict[str, Any] | None = None
    nc_name: str | None = None
    ncs = (kubectl_json(["get", "nodeclaims", "-l", "karpenter.sh/nodepool=gpu-spot"]).get("items") or [])
    for nc in ncs:
        if (nc.get("status") or {}).get("nodeName") == node_name:
            nc_obj = nc
            nc_name = nc["metadata"]["name"]
            break

    ami_id = (nc_obj.get("status") or {}).get("imageID") if nc_obj else None
    if not ami_id and instance_id:
        ami_id = run_cmd(
            [
                "aws",
                "ec2",
                "describe-instances",
                "--region",
                region,
                "--instance-ids",
                instance_id,
                "--query",
                "Reservations[0].Instances[0].ImageId",
                "--output",
                "text",
            ],
            check=False,
        ).strip() or None

    spot_price_start = fetch_live_spot_price(region, instance_type, az)

    # Wait for Pod Ready (up to 20 min for ~10 GB pull + weights + compile)
    print(f"    Waiting for pod/{pod_name} Ready (timeout 20m)...", flush=True)
    wait_res = subprocess.run(
        [
            "kubectl",
            "wait",
            "--for=condition=Ready",
            f"pod/{pod_name}",
            "-n",
            namespace,
            "--timeout=20m",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if wait_res.returncode != 0:
        pod_after = kubectl_json(["get", "pod", pod_name, "-n", namespace], check=False)
        reason_detail = wait_res.stderr.strip() or wait_res.stdout.strip()
        is_interrupted = not pod_after or (pod_after.get("status") or {}).get("reason") in {
            "Evicted",
            "NodeLost",
            "Preempted",
        }
        outcome = "interrupted" if is_interrupted else "failed"
        fail_record = {
            "schema_version": "1.0.0",
            "run_id": run_id,
            "scenario": scenario,
            "run_index": run_index,
            "outcome": outcome,
            "failure_reason": f"Pod {pod_name} did not become Ready: {reason_detail}",
            "experiment_label": experiment_label,
            "provenance": {
                "region": region,
                "availability_zone": az,
                "instance_type": instance_type,
                "capacity_type": cap_type,
                "ami_id": ami_id,
                "kubernetes_version": kube_version,
                "karpenter_version": KARPENTER_VERSION,
                "gpu_name": None,
                "gpu_driver_version": None,
                "node_name": node_name,
                "instance_id": instance_id,
                "nodeclaim_name": nc_name if scenario == "fresh-node" else None,
                "repo_commit_sha": repo_sha,
            },
            "prices": {
                "currency": "USD",
                "spot_price_start_usd_hr": spot_price_start,
                "spot_price_source": "aws ec2 describe-spot-price-history",
                "on_demand_price_usd_hr": on_demand_price,
                "on_demand_price_source": "aws pricing get-products",
                "retrieved_at_utc": format_rfc3339(datetime.now(UTC)),
            },
            "artifact": {
                "image_digest": image_digest,
                "image_size_bytes": None,
                "model_id": MODEL_ID,
                "model_revision": None,
                "model_size_bytes": None,
                "model_checkpoint_size_gib": None,
                "chart_version": CHART_VERSION,
                "vllm_version": VLLM_VERSION,
                "compile_cache": "cold",
                "weights_cache": "cold",
                "probes": probes,
            },
            "timestamps_utc": {
                k: (pod_created if k == "pod_created" else None)
                for k in (
                    "pod_created",
                    "nodeclaim_created",
                    "nodeclaim_launched",
                    "nodeclaim_registered",
                    "nodeclaim_initialized",
                    "node_ready",
                    "pod_scheduled",
                    "image_pulling",
                    "image_pulled",
                    "container_created",
                    "container_started",
                    "weights_download_start",
                    "weights_download_end",
                    "weights_loaded",
                    "torch_compile_start",
                    "torch_compile_end",
                    "engine_init_done",
                    "application_startup_complete",
                    "pod_ready",
                    "first_request_sent",
                    "first_request_first_token",
                )
            },
            "durations_s": {
                k: None
                for k in (
                    "gap_pod_created_to_nodeclaim_s",
                    "node_ready_s",
                    "gap_node_ready_to_pod_scheduled_s",
                    "gap_pod_created_to_pod_scheduled_s",
                    "image_pull_s",
                    "kubelet_image_pull_s",
                    "gap_image_pulled_to_container_created_s",
                    "gap_container_created_to_started_s",
                    "weights_download_s",
                    "weights_load_s",
                    "weights_download_to_loaded_s",
                    "torch_compile_s",
                    "engine_init_s",
                    "engine_ready_s",
                    "startup_complete_to_pod_ready_s",
                    "total_pod_created_to_ready_s",
                )
            },
            "first_request": None,
            "spot_events": {
                "interruptions": 1 if is_interrupted else 0,
                "insufficient_capacity_failures": len(spot_events_list),
                "minutes_of_work_redone": 0.0,
                "events": spot_events_list,
            },
        }
        validate_cold_start_result(fail_record)
        out_path = out_dir / f"{run_id}.json"
        out_path.write_text(json.dumps(fail_record, indent=2) + "\n", encoding="utf-8")
        return fail_record, node_name, instance_id

    # Immediately measure first-request streaming TTFT right after Ready (Item 3)
    print("    Pod Ready! Sending first streaming /v1/chat/completions from system node...", flush=True)
    fr_raw = measure_first_request_ttft(namespace, run_id)
    print(
        f"    First request TTFT: {fr_raw.get('ttft_ms')} ms (HTTP {fr_raw.get('http_status')})",
        flush=True,
    )

    # Re-fetch finalized Pod, Node, NodeClaim, Events, Logs, and in-pod GPU/cache metadata
    pod_obj = kubectl_json(["get", "pod", pod_name, "-n", namespace])
    node_obj = kubectl_json(["get", "node", node_name])
    if nc_name:
        nc_obj = kubectl_json(["get", "nodeclaim", nc_name], check=False) or nc_obj
    events = collect_pod_events(namespace, pod_uid)
    vllm_logs = run_cmd(["kubectl", "logs", "-n", namespace, pod_name, "--timestamps"], timeout=120)
    vllm_parsed = parse_vllm_logs(vllm_logs)
    runtime_info = inspect_pod_gpu_and_model_cache(namespace, pod_name, MODEL_ID)

    # Extract event timestamps
    pulling_ts: str | None = None
    pulled_ts: str | None = None
    kubelet_pull_s: float | None = None
    image_size_bytes: int | None = None
    created_ts: str | None = None

    for ev in events:
        reason = ev.get("reason", "")
        ts = extract_event_timestamp(ev)
        msg = ev.get("message", "")
        if reason == "Pulling" and pulling_ts is None:
            pulling_ts = ts
        elif reason == "Pulled" and pulled_ts is None:
            pulled_ts = ts
            kubelet_pull_s, parsed_size, _ = parse_pulled_event_message(msg)
            if parsed_size is not None:
                image_size_bytes = parsed_size
        elif reason == "Created" and created_ts is None:
            created_ts = ts

    if image_size_bytes is None:
        image_size_bytes = lookup_image_size_on_node(node_obj, raw_image_digest)

    c_statuses = (pod_obj.get("status") or {}).get("containerStatuses") or [{}]
    container_started = ((c_statuses[0].get("state") or {}).get("running") or {}).get("startedAt")

    is_fresh = scenario == "fresh-node"
    timestamps_utc: dict[str, str | None] = {
        "pod_created": pod_obj["metadata"].get("creationTimestamp"),
        "nodeclaim_created": (nc_obj["metadata"].get("creationTimestamp") if is_fresh and nc_obj else None),
        "nodeclaim_launched": (extract_condition_time(nc_obj, "Launched") if is_fresh else None),
        "nodeclaim_registered": (extract_condition_time(nc_obj, "Registered") if is_fresh else None),
        "nodeclaim_initialized": (extract_condition_time(nc_obj, "Initialized") if is_fresh else None),
        "node_ready": (extract_condition_time(node_obj, "Ready") if is_fresh else None),
        "pod_scheduled": extract_condition_time(pod_obj, "PodScheduled"),
        "image_pulling": pulling_ts,
        "image_pulled": pulled_ts,
        "container_created": created_ts,
        "container_started": container_started,
        "weights_download_start": vllm_parsed.get("weights_download_start"),
        "weights_download_end": vllm_parsed.get("weights_download_end"),
        "weights_loaded": vllm_parsed.get("weights_loaded"),
        "torch_compile_start": vllm_parsed.get("torch_compile_start"),
        "torch_compile_end": vllm_parsed.get("torch_compile_end"),
        "engine_init_done": vllm_parsed.get("engine_init_done"),
        "application_startup_complete": vllm_parsed.get("application_startup_complete"),
        "pod_ready": extract_condition_time(pod_obj, "Ready"),
        "first_request_sent": fr_raw.get("sent_utc"),
        "first_request_first_token": fr_raw.get("first_token_utc"),
    }

    durations_s = compute_durations(
        scenario=scenario,
        timestamps_utc=timestamps_utc,
        kubelet_image_pull_s=kubelet_pull_s,
        vllm_parsed=vllm_parsed,
    )

    record = {
        "schema_version": "1.0.0",
        "run_id": run_id,
        "scenario": scenario,
        "run_index": run_index,
        "outcome": "ok",
        "failure_reason": None,
        "experiment_label": experiment_label,
        "provenance": {
            "region": region,
            "availability_zone": az,
            "instance_type": instance_type,
            "capacity_type": cap_type,
            "ami_id": ami_id,
            "kubernetes_version": kube_version,
            "karpenter_version": KARPENTER_VERSION,
            "gpu_name": runtime_info.get("gpu_name"),
            "gpu_driver_version": runtime_info.get("gpu_driver_version"),
            "node_name": node_name,
            "instance_id": instance_id,
            "nodeclaim_name": nc_name if is_fresh else None,
            "repo_commit_sha": repo_sha,
        },
        "prices": {
            "currency": "USD",
            "spot_price_start_usd_hr": spot_price_start,
            "spot_price_source": "aws ec2 describe-spot-price-history",
            "on_demand_price_usd_hr": on_demand_price,
            "on_demand_price_source": "aws pricing get-products",
            "retrieved_at_utc": format_rfc3339(datetime.now(UTC)),
        },
        "artifact": {
            "image_digest": image_digest,
            "image_size_bytes": image_size_bytes,
            "model_id": MODEL_ID,
            "model_revision": runtime_info.get("model_revision"),
            "model_size_bytes": runtime_info.get("model_size_bytes"),
            "model_checkpoint_size_gib": vllm_parsed.get("model_checkpoint_size_gib"),
            "chart_version": CHART_VERSION,
            "vllm_version": VLLM_VERSION,
            "compile_cache": "cold",
            "weights_cache": "cold",
            "probes": probes,
        },
        "timestamps_utc": timestamps_utc,
        "durations_s": durations_s,
        "first_request": {
            "ttft_ms": fr_raw.get("ttft_ms"),
            "e2el_ms": fr_raw.get("e2el_ms"),
            "http_status": fr_raw.get("http_status"),
            "completion_tokens": fr_raw.get("completion_tokens"),
            "model": fr_raw.get("model"),
        },
        "spot_events": {
            "interruptions": 0,
            "insufficient_capacity_failures": len(spot_events_list),
            "minutes_of_work_redone": 0.0,
            "events": spot_events_list,
        },
    }

    validate_cold_start_result(record)
    out_path = out_dir / f"{run_id}.json"
    out_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(
        f"    Saved {out_path.relative_to(ROOT_DIR)} | "
        f"total={durations_s['total_pod_created_to_ready_s']}s | "
        f"engine_ready={durations_s['engine_ready_s']}s | "
        f"ttft={record['first_request']['ttft_ms']}ms",
        flush=True,
    )
    return record, node_name, instance_id


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Milestone 2.1 cold-start measurements.")
    parser.add_argument(
        "--date",
        default=datetime.now(UTC).strftime("%Y-%m-%d"),
        help="Date folder under bench/results/cold-start/<date> (default: UTC today).",
    )
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--namespace", default="inference")
    parser.add_argument("--instance-type", default="g5.xlarge", choices=["g5.xlarge", "g6.xlarge"])
    parser.add_argument("--fresh-runs", type=int, default=3)
    parser.add_argument("--fresh-start-index", type=int, default=1)
    parser.add_argument("--warm-runs", type=int, default=3)
    parser.add_argument("--spot-timeout-minutes", type=int, default=20)
    parser.add_argument("--out-dir", default=None, help="Optional explicit output directory for raw JSON files.")
    parser.add_argument("--no-report", action="store_true", help="Do not overwrite bench/cold-start.md.")
    parser.add_argument("--image-repo", default=None, help="Optional override for vLLM image.repository (exact same digest).")
    parser.add_argument("--recorded-image-digest", default=None, help="Redacted image_digest string written into raw JSON (never store AWS account IDs).")
    parser.add_argument("--experiment-label", default=None, help="Non-null experiment label for non-baseline runs.")
    args = parser.parse_args()

    out_dir = Path(args.out_dir) if args.out_dir else (ROOT_DIR / "bench" / "results" / "cold-start" / args.date)
    if not out_dir.is_absolute():
        out_dir = ROOT_DIR / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = ROOT_DIR / "bench" / "cold-start.md"

    repo_sha = git_commit_sha()
    kube_version = get_kube_server_version()
    on_demand_price = fetch_live_on_demand_price(args.region, args.instance_type)

    print(
        f"Cold-start suite: instance={args.instance_type}, region={args.region}, "
        f"fresh={args.fresh_runs}, warm={args.warm_runs}, out={out_dir.relative_to(ROOT_DIR)}",
        flush=True,
    )

    # Pre-clean any leftover vLLM deployment and verify 0 GPU nodes before Fresh 1
    run_cmd(["kubectl", "scale", "deployment/vllm", "-n", args.namespace, "--replicas=0"], check=False)
    wait_for_zero_vllm_pods(args.namespace)
    wait_for_zero_gpu_nodes(args.region, None)

    kept_warm_node: str | None = None
    all_runs: list[dict[str, Any]] = []
    spot_blocked = False

    try:
        # Phase 1: Fresh-node runs (start_index..start_index+N-1)
        for offset in range(args.fresh_runs):
            i = args.fresh_start_index + offset
            rec, node_name, inst_id = execute_single_run(
                scenario="fresh-node",
                run_index=i,
                region=args.region,
                namespace=args.namespace,
                instance_type=args.instance_type,
                spot_timeout_s=args.spot_timeout_minutes * 60,
                out_dir=out_dir,
                repo_sha=repo_sha,
                kube_version=kube_version,
                on_demand_price=on_demand_price,
                first_deploy=(offset == 0),
                image_repo_override=args.image_repo,
                recorded_image_digest=args.recorded_image_digest,
                experiment_label=args.experiment_label,
            )
            all_runs.append(rec)
            if rec["outcome"] != "ok":
                spot_blocked = True
                break

            if offset + 1 < args.fresh_runs:
                print(f"--> Scaling vLLM to 0 and waiting for {inst_id} full termination...", flush=True)
                run_cmd(["kubectl", "scale", "deployment/vllm", "-n", args.namespace, "--replicas=0"])
                wait_for_zero_vllm_pods(args.namespace)
                wait_for_zero_gpu_nodes(args.region, inst_id)
            else:
                # Keep the node from Fresh 3 for Warm 1..3 (Item 5)
                if args.warm_runs > 0 and node_name:
                    kept_warm_node = node_name
                    print(
                        f"--> Keeping node {kept_warm_node} for warm runs "
                        "(annotating karpenter.sh/do-not-disrupt=true)...",
                        flush=True,
                    )
                    run_cmd(
                        [
                            "kubectl",
                            "annotate",
                            "node",
                            kept_warm_node,
                            "karpenter.sh/do-not-disrupt=true",
                            "--overwrite",
                        ]
                    )

        # Phase 2: Warm-node runs (1..M) on the kept node (image cached; weights & compile cache cold)
        if not spot_blocked and kept_warm_node and args.warm_runs > 0:
            for j in range(1, args.warm_runs + 1):
                print(f"--> Scaling vLLM to 0 before warm-node #{j}...", flush=True)
                run_cmd(["kubectl", "scale", "deployment/vllm", "-n", args.namespace, "--replicas=0"])
                wait_for_zero_vllm_pods(args.namespace)
                rec, _, _ = execute_single_run(
                    scenario="warm-node",
                    run_index=j,
                    region=args.region,
                    namespace=args.namespace,
                    instance_type=args.instance_type,
                    spot_timeout_s=args.spot_timeout_minutes * 60,
                    out_dir=out_dir,
                    repo_sha=repo_sha,
                    kube_version=kube_version,
                    on_demand_price=on_demand_price,
                    first_deploy=False,
                    image_repo_override=args.image_repo,
                    recorded_image_digest=args.recorded_image_digest,
                    experiment_label=args.experiment_label,
                )
                all_runs.append(rec)
                if rec["outcome"] != "ok":
                    spot_blocked = True
                    break
    finally:
        print("--> Cleanup: scaling vLLM to 0 and removing any do-not-disrupt annotation...", flush=True)
        run_cmd(["kubectl", "scale", "deployment/vllm", "-n", args.namespace, "--replicas=0"], check=False)
        if kept_warm_node:
            run_cmd(
                ["kubectl", "annotate", "node", kept_warm_node, "karpenter.sh/do-not-disrupt-"],
                check=False,
            )

        # Render bench/cold-start.md from all raw JSON files saved under out_dir
        disk_runs = [
            json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(out_dir.glob("*.json"))
        ]
        if disk_runs and not args.no_report:
            md = render_cold_start_markdown(
                disk_runs,
                results_rel_dir=str(out_dir.relative_to(ROOT_DIR)),
            )
            report_path.write_text(md, encoding="utf-8")
            print(f"--> Wrote {report_path.relative_to(ROOT_DIR)} from {len(disk_runs)} raw JSON file(s).", flush=True)

    return 2 if spot_blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())
