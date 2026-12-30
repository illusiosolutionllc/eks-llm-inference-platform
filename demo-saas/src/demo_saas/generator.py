"""HTTP traffic generator driving synthetic DEMO requests through the LiteLLM gateway."""

from __future__ import annotations

import concurrent.futures
import json
import random
import time
import urllib.error
import urllib.request
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from demo_saas import DATA_LABEL
from demo_saas.catalog import (
    CUSTOMERS,
    FEATURES,
    Customer,
    FeatureConfig,
    build_messages,
    pick_customer,
    pick_feature,
    prompt_fingerprint,
)

# Reference per-token pricing used only when gateway response omits x-litellm-response-cost header.
FALLBACK_PER_TOKEN_USD: dict[str, tuple[float, float]] = {
    "vllm-qwen-1.5b": (0.00000002, 0.00000008),
    "bedrock-nova-micro": (0.000000035, 0.00000014),
}


@dataclass(frozen=True)
class RequestRecord:
    data_label: str
    timestamp_utc: str
    request_id: str
    session_id: str
    mode: str
    attempt: int
    feature: str
    customer_id: str
    company_name: str
    plan: str
    plan_price_usd_mo: float
    model: str
    prompt_sha256: str
    status_code: int
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    format_check_passed: bool
    error: str | None


def _post_chat_completion(
    *,
    base_url: str,
    api_key: str,
    payload: dict[str, Any],
    timeout_s: float = 60.0,
) -> tuple[int, dict[str, Any], dict[str, str], float]:
    url = f"{base_url.rstrip('/')}/v1/chat/completions"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            headers = {k.lower(): v for k, v in resp.headers.items()}
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = {"raw": raw}
            return resp.status, parsed, headers, elapsed_ms
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"error": raw}
        return exc.code, parsed, headers, elapsed_ms


def _extract_cost_usd(model: str, headers: dict[str, str], prompt_tokens: int, completion_tokens: int) -> float:
    hdr_cost = headers.get("x-litellm-response-cost")
    if hdr_cost:
        try:
            return float(hdr_cost)
        except ValueError:
            pass
    in_rate, out_rate = FALLBACK_PER_TOKEN_USD.get(model, (0.00000005, 0.0000002))
    return (prompt_tokens * in_rate) + (completion_tokens * out_rate)


def _check_json_classification(content: str) -> bool:
    try:
        obj = json.loads(content.strip())
    except json.JSONDecodeError:
        return False
    return isinstance(obj, dict) and "category" in obj and "priority" in obj


def execute_session(
    *,
    seq_id: int,
    base_url: str,
    feature_keys: dict[str, str],
    model_overrides: dict[str, str] | None,
    mode: str,
    seed: int,
    max_retry_attempts: int = 5,
    timeout_s: float = 60.0,
) -> list[RequestRecord]:
    """Execute one logical user request (or a multi-attempt retry storm in retry-storm mode)."""
    rng = random.Random(seed + seq_id)
    customer: Customer = pick_customer(rng)
    allowed = ["classify"] if mode == "retry-storm" else None
    feature: FeatureConfig = pick_feature(rng, allowed=allowed)
    model = (model_overrides or {}).get(feature.name) or feature.default_model
    api_key = feature_keys[feature.name]

    session_id = f"demo-sess-{uuid.uuid5(uuid.NAMESPACE_OID, f'{seed}-{mode}-{seq_id}')}"
    messages = build_messages(feature=feature, customer=customer, mode=mode, rng=rng, seq_id=seq_id)

    attempts = max_retry_attempts if (mode == "retry-storm" and feature.retry_prone) else 1
    records: list[RequestRecord] = []

    for attempt in range(1, attempts + 1):
        req_id = f"{session_id}-a{attempt}"
        fp = prompt_fingerprint(messages)
        payload: dict[str, Any] = {
            "model": model,
            "user": customer.customer_id,
            "messages": messages,
            "max_tokens": feature.max_tokens,
            "temperature": 0.0 if mode == "duplicates" else 0.2,
            "metadata": {
                "data_label": DATA_LABEL,
                "feature": feature.name,
                "plan": customer.plan.name,
                "session_id": session_id,
                "mode": mode,
                "attempt": attempt,
            },
        }

        status = 0
        resp: dict[str, Any] = {}
        headers: dict[str, str] = {}
        latency_ms = 0.0
        err_msg: str | None = None
        try:
            status, resp, headers, latency_ms = _post_chat_completion(
                base_url=base_url,
                api_key=api_key,
                payload=payload,
                timeout_s=timeout_s,
            )
            if status >= 400:
                err_msg = str(resp.get("error") or resp)[:240]
        except Exception as exc:  # noqa: BLE001
            err_msg = str(exc)[:240]

        usage = resp.get("usage") if isinstance(resp.get("usage"), dict) else {}
        p_tok = int(usage.get("prompt_tokens") or 0)
        c_tok = int(usage.get("completion_tokens") or 0)
        content = ""
        choices = resp.get("choices")
        if isinstance(choices, list) and choices:
            msg = choices[0].get("message") if isinstance(choices[0], dict) else {}
            if isinstance(msg, dict):
                content = str(msg.get("content") or "")

        # In retry-storm mode, deliberately enforce an impossible extra schema key on attempts 1..N-1
        # so the generator reproduces a classic growing-context validation retry storm.
        if mode == "retry-storm" and attempt < attempts:
            format_ok = False
        elif feature.name == "classify":
            format_ok = status == 200 and _check_json_classification(content)
        else:
            format_ok = status == 200

        cost = _extract_cost_usd(model, headers, p_tok, c_tok) if status == 200 else 0.0
        records.append(
            RequestRecord(
                data_label=DATA_LABEL,
                timestamp_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                request_id=req_id,
                session_id=session_id,
                mode=mode,
                attempt=attempt,
                feature=feature.name,
                customer_id=customer.customer_id,
                company_name=customer.company_name,
                plan=customer.plan.name,
                plan_price_usd_mo=customer.plan.monthly_price_usd,
                model=model,
                prompt_sha256=fp,
                status_code=status,
                latency_ms=round(latency_ms, 2),
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                cost_usd=round(cost, 8),
                format_check_passed=format_ok,
                error=err_msg,
            )
        )

        if format_ok or status >= 500 or status == 401 or status == 429:
            break

        # Append assistant reply + growing schema validation error to context for the next retry.
        messages = [
            *messages,
            {"role": "assistant", "content": content or "(empty response)"},
            {
                "role": "user",
                "content": (
                    f"Validation failed on attempt {attempt}: missing required strict schema wrapper "
                    "'classification_v2'. Re-emit full JSON including all original fields and diagnostics."
                ),
            },
        ]

    return records


def run_workload(
    *,
    base_url: str,
    feature_keys: dict[str, str],
    mode: str = "normal",
    num_requests: int = 30,
    duration_s: float | None = None,
    concurrency: int = 4,
    seed: int = 42,
    model_overrides: dict[str, str] | None = None,
    out_jsonl: Path | None = None,
    timeout_s: float = 60.0,
) -> list[RequestRecord]:
    """Run synthetic DEMO SaaS traffic and optionally persist JSONL request logs."""
    if mode not in {"normal", "retry-storm", "duplicates"}:
        raise ValueError(f"Unsupported mode: {mode!r}")
    for fname in FEATURES:
        if fname not in feature_keys or not feature_keys[fname]:
            raise ValueError(f"Missing gateway virtual key for feature {fname!r}")

    all_records: list[RequestRecord] = []
    deadline = (time.monotonic() + duration_s) if duration_s and duration_s > 0 else None

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        if deadline is None:
            futs = [
                pool.submit(
                    execute_session,
                    seq_id=i,
                    base_url=base_url,
                    feature_keys=feature_keys,
                    model_overrides=model_overrides,
                    mode=mode,
                    seed=seed,
                    timeout_s=timeout_s,
                )
                for i in range(num_requests)
            ]
            for fut in concurrent.futures.as_completed(futs):
                all_records.extend(fut.result())
        else:
            seq = 0
            in_flight: set[concurrent.futures.Future[list[RequestRecord]]] = set()
            while time.monotonic() < deadline or in_flight:
                while time.monotonic() < deadline and len(in_flight) < max(1, concurrency):
                    in_flight.add(
                        pool.submit(
                            execute_session,
                            seq_id=seq,
                            base_url=base_url,
                            feature_keys=feature_keys,
                            model_overrides=model_overrides,
                            mode=mode,
                            seed=seed,
                            timeout_s=timeout_s,
                        )
                    )
                    seq += 1
                done, in_flight = concurrent.futures.wait(
                    in_flight, timeout=0.5, return_when=concurrent.futures.FIRST_COMPLETED
                )
                for fut in done:
                    all_records.extend(fut.result())

    all_records.sort(key=lambda r: (r.timestamp_utc, r.request_id))
    if out_jsonl is not None:
        out_jsonl.parent.mkdir(parents=True, exist_ok=True)
        with out_jsonl.open("w", encoding="utf-8") as fh:
            for rec in all_records:
                fh.write(json.dumps(asdict(rec)) + "\n")
    return all_records


def render_demo_summary(records: list[RequestRecord]) -> str:
    """Render a DEMO-labelled Markdown summary by feature and by top customer."""
    total_calls = len(records)
    ok_calls = sum(1 for r in records if r.status_code == 200)
    retry_calls = sum(1 for r in records if r.attempt > 1)
    fp_counts: dict[str, int] = defaultdict(int)
    for r in records:
        fp_counts[r.prompt_sha256] += 1
    dup_calls = sum(c - 1 for c in fp_counts.values() if c > 1)

    by_feat: dict[str, dict[str, float]] = defaultdict(lambda: {"calls": 0, "in": 0, "out": 0, "cost": 0.0})
    by_cust: dict[str, dict[str, Any]] = {}
    cust_map = {c.customer_id: c for c in CUSTOMERS}
    for r in records:
        f = by_feat[r.feature]
        f["calls"] += 1
        f["in"] += r.prompt_tokens
        f["out"] += r.completion_tokens
        f["cost"] += r.cost_usd

        c = by_cust.setdefault(
            r.customer_id,
            {
                "plan": r.plan,
                "price": cust_map[r.customer_id].plan.monthly_price_usd if r.customer_id in cust_map else 0.0,
                "calls": 0,
                "cost": 0.0,
            },
        )
        c["calls"] += 1
        c["cost"] += r.cost_usd

    lines = [
        f"# {DATA_LABEL} SaaS Traffic Summary (DATA LABEL: {DATA_LABEL})",
        "",
        (
            f"- **Total gateway calls ({DATA_LABEL}):** {total_calls} "
            f"(HTTP 200: {ok_calls}, retries: {retry_calls}, duplicate prompts: {dup_calls})"
        ),
        f"- **Total estimated gateway spend ({DATA_LABEL}):** ${sum(r.cost_usd for r in records):.6f}",
        "",
        f"## Spend by Feature ({DATA_LABEL})",
        "",
        "| Feature | Calls | Prompt Tokens | Completion Tokens | Est. Spend (USD) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for fname in sorted(by_feat):
        f = by_feat[fname]
        lines.append(
            f"| `{fname}` | {int(f['calls'])} | {int(f['in'])} | {int(f['out'])} | ${f['cost']:.6f} |"
        )

    lines.extend(
        [
            "",
            f"## Top Customers by Spend ({DATA_LABEL})",
            "",
            "| Customer ID | Plan | Plan Price/mo | Calls | Est. Spend (USD) |",
            "| --- | --- | ---: | ---: | ---: |",
        ]
    )
    for cid, c in sorted(by_cust.items(), key=lambda kv: kv[1]["cost"], reverse=True)[:10]:
        lines.append(f"| `{cid}` | {c['plan']} | ${c['price']:.0f} | {c['calls']} | ${c['cost']:.6f} |")
    lines.append("")
    return "\n".join(lines)
