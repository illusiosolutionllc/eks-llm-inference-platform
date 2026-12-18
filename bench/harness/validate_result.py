"""Validation and statistical helpers for benchmark raw JSON results."""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

SCHEMA_PATH = Path(__file__).with_name("result.schema.json")
RERUN_SPREAD_THRESHOLD = 0.10


def load_schema() -> dict[str, Any]:
    with SCHEMA_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_result(payload: dict[str, Any]) -> None:
    """Validate a raw benchmark result dict against result.schema.json and cross-field rules."""
    validator = Draft202012Validator(load_schema(), format_checker=FormatChecker())
    validator.validate(payload)

    engine = payload["engine"]
    if engine["vllm_server_version"] != engine["vllm_client_version"]:
        raise ValueError(
            "vLLM server and client versions must match: "
            f"{engine['vllm_server_version']} != {engine['vllm_client_version']}"
        )

    workload = payload["workload"]
    if workload["dataset_name"] == "prefix_repetition":
        expected_in = workload["prefix_tokens"] + workload["suffix_tokens"]
        if workload["input_tokens"] != expected_in:
            raise ValueError(
                f"shared-prefix input_tokens ({workload['input_tokens']}) "
                f"must equal prefix_tokens + suffix_tokens ({expected_in})"
            )

    metrics = payload.get("metrics")
    sla = payload["sla_evaluation"]
    if payload["outcome"] == "ok" and metrics is not None:
        targets = workload["goodput_targets_ms"]
        expected_ttft = metrics["ttft_ms"]["p95"] <= targets["ttft"]
        expected_tpot = metrics["tpot_ms"]["p95"] <= targets["tpot"]
        expected_all = expected_ttft and expected_tpot
        if (
            sla["meets_p95_ttft"] != expected_ttft
            or sla["meets_p95_tpot"] != expected_tpot
            or sla["meets_all_p95_targets"] != expected_all
        ):
            raise ValueError(
                "sla_evaluation flags do not match metrics.p95 vs workload.goodput_targets_ms"
            )


def summarize_trials(values: list[float]) -> dict[str, float | bool]:
    """Return median, min, max, relative spread, and whether a rerun is required (>10% spread).

    Per METHOD.md, settings are always reported as median and min-max across 3 trials,
    never as an average of p95s.
    """
    if len(values) < 3:
        raise ValueError(f"At least 3 trials are required, got {len(values)}")

    med = float(statistics.median(values))
    lo = float(min(values))
    hi = float(max(values))
    spread = ((hi - lo) / med) if med > 0 else (0.0 if hi == lo else float("inf"))
    return {
        "median": med,
        "min": lo,
        "max": hi,
        "relative_spread": spread,
        "needs_rerun": spread > RERUN_SPREAD_THRESHOLD,
    }
