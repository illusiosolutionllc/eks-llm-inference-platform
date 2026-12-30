#!/usr/bin/env python3
"""Provision LiteLLM virtual keys per AI feature and run Milestone 3.1 auth smoke checks.

Features provisioned (with budgets & rate limits):
- support-reply: $10.00 max_budget, 120 rpm, 150,000 tpm
- summarise:     $10.00 max_budget,  60 rpm, 200,000 tpm
- classify:      $5.00  max_budget, 240 rpm, 100,000 tpm

Secrets are read directly from Kubernetes Secret `gateway/litellm-secrets`, never
printed to stdout/stderr, and saved locally with chmod 600 to `.runtime/gateway-keys.env`.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]

FEATURE_KEY_SPECS: list[dict[str, Any]] = [
    {
        "alias": "support-reply",
        "env_var": "LITELLM_KEY_SUPPORT_REPLY",
        "max_budget": 10.0,
        "rpm_limit": 120,
        "tpm_limit": 150000,
        "models": ["vllm-qwen-1.5b", "bedrock-nova-micro"],
        "metadata": {"feature": "support-reply", "data_label": "DEMO"},
    },
    {
        "alias": "summarise",
        "env_var": "LITELLM_KEY_SUMMARISE",
        "max_budget": 10.0,
        "rpm_limit": 60,
        "tpm_limit": 200000,
        "models": ["vllm-qwen-1.5b", "bedrock-nova-micro"],
        "metadata": {"feature": "summarise", "data_label": "DEMO"},
    },
    {
        "alias": "classify",
        "env_var": "LITELLM_KEY_CLASSIFY",
        "max_budget": 5.0,
        "rpm_limit": 240,
        "tpm_limit": 100000,
        "models": ["vllm-qwen-1.5b", "bedrock-nova-micro"],
        "metadata": {"feature": "classify", "data_label": "DEMO"},
    },
]


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _get_master_key(namespace: str) -> str:
    raw = subprocess.check_output(
        [
            "kubectl",
            "get",
            "secret",
            "litellm-secrets",
            "-n",
            namespace,
            "-o",
            "jsonpath={.data.master_key}",
        ],
        text=True,
    ).strip()
    if not raw:
        raise RuntimeError(f"Secret {namespace}/litellm-secrets missing master_key")
    return base64.b64decode(raw).decode("utf-8")


def _http_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: int = 30,
) -> tuple[int, dict[str, Any] | str]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(body)
            except json.JSONDecodeError:
                return resp.status, body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, body


def _wait_port_forward(base_url: str, timeout_s: int = 30) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            code, _ = _http_json(f"{base_url}/health/readiness", timeout=3)
            if code == 200:
                return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(1)
    raise RuntimeError(f"Timed out waiting for LiteLLM port-forward at {base_url}")


def _write_keys_file(path: Path, entries: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Ephemeral LiteLLM virtual keys for local demo-saas & verification (chmod 600, gitignored)",
        f"LITELLM_BASE_URL={entries['LITELLM_BASE_URL']}",
    ]
    for spec in FEATURE_KEY_SPECS:
        var = spec["env_var"]
        lines.append(f"{var}={entries[var]}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Provision LiteLLM feature virtual keys and run auth smoke test.")
    parser.add_argument("--namespace", default="gateway")
    parser.add_argument("--out-env", type=Path, default=ROOT_DIR / ".runtime" / "gateway-keys.env")
    parser.add_argument("--skip-bedrock-smoke", action="store_true")
    args = parser.parse_args(argv)

    master_key = _get_master_key(args.namespace)
    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    pf = subprocess.Popen(
        ["kubectl", "port-forward", "-n", args.namespace, "svc/litellm", f"{port}:4000"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_port_forward(base_url)
        master_headers = {"Authorization": f"Bearer {master_key}"}

        # 1. Verify unauthenticated request is rejected (HTTP 401).
        unauth_code, _ = _http_json(
            f"{base_url}/v1/chat/completions",
            method="POST",
            payload={
                "model": "bedrock-nova-micro",
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 8,
            },
        )
        if unauth_code != 401:
            raise RuntimeError(f"Expected HTTP 401 without API key, got HTTP {unauth_code}")
        print("    OK unauthenticated request rejected (HTTP 401).")

        # 2. Generate one virtual key per AI feature with budget & rate limits.
        generated: dict[str, str] = {"LITELLM_BASE_URL": "http://litellm.gateway.svc.cluster.local:4000"}
        for spec in FEATURE_KEY_SPECS:
            code, resp = _http_json(
                f"{base_url}/key/generate",
                method="POST",
                headers=master_headers,
                payload={
                    "key_alias": spec["alias"],
                    "max_budget": spec["max_budget"],
                    "rpm_limit": spec["rpm_limit"],
                    "tpm_limit": spec["tpm_limit"],
                    "models": spec["models"],
                    "metadata": spec["metadata"],
                },
            )
            if code != 200 or not isinstance(resp, dict) or not resp.get("key"):
                raise RuntimeError(f"Failed generating key for {spec['alias']}: HTTP {code}")
            generated[spec["env_var"]] = str(resp["key"])
            print(
                f"    OK provisioned virtual key alias={spec['alias']} "
                f"(budget=${spec['max_budget']:.2f}, rpm={spec['rpm_limit']}, tpm={spec['tpm_limit']})."
            )

        _write_keys_file(args.out_env, generated)

        # 3. Verify authenticated request with virtual key + customer ID works on Bedrock Converse.
        if not args.skip_bedrock_smoke:
            smoke_key = generated["LITELLM_KEY_CLASSIFY"]
            smoke_code, smoke_resp = _http_json(
                f"{base_url}/v1/chat/completions",
                method="POST",
                headers={"Authorization": f"Bearer {smoke_key}"},
                payload={
                    "model": "bedrock-nova-micro",
                    "user": "demo-cust-001",
                    "messages": [{"role": "user", "content": "Reply with one word: ok"}],
                    "max_tokens": 12,
                },
                timeout=60,
            )
            if smoke_code != 200 or not isinstance(smoke_resp, dict):
                raise RuntimeError(f"Bedrock smoke check failed: HTTP {smoke_code} {smoke_resp}")
            usage = smoke_resp.get("usage") or {}
            print(
                "    OK authenticated Bedrock Converse call via Pod Identity succeeded "
                f"(HTTP 200, prompt_tokens={usage.get('prompt_tokens')}, "
                f"completion_tokens={usage.get('completion_tokens')})."
            )

        # 4. Verify Prometheus /metrics endpoint is exposed with Bearer auth (no Enterprise license needed).
        metrics_code, metrics_body = _http_json(f"{base_url}/metrics", headers=master_headers, timeout=10)
        if metrics_code != 200 or not isinstance(metrics_body, str):
            raise RuntimeError(f"Expected HTTP 200 from /metrics, got HTTP {metrics_code}")
        has_spend = "litellm_spend_metric" in metrics_body or "litellm_proxy_total_requests_metric" in metrics_body
        print(f"    OK /metrics returned HTTP 200 with master key ({len(metrics_body)} bytes, litellm_metrics={has_spend}).")
        return 0
    finally:
        pf.terminate()
        try:
            pf.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pf.kill()


if __name__ == "__main__":
    raise SystemExit(main())
