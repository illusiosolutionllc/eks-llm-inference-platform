"""CLI entry point for the synthetic DEMO SaaS workload generator."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from demo_saas.catalog import FEATURES
from demo_saas.generator import render_demo_summary, run_workload


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run synthetic DEMO SaaS traffic through LiteLLM.")
    parser.add_argument("--base-url", default=None, help="LiteLLM base URL (default: $LITELLM_BASE_URL).")
    parser.add_argument(
        "--keys-env",
        type=Path,
        default=Path(".runtime/gateway-keys.env"),
        help="Optional env file holding per-feature virtual keys.",
    )
    parser.add_argument("--mode", choices=["normal", "retry-storm", "duplicates"], default="normal")
    parser.add_argument("--requests", type=int, default=30, help="Logical sessions to run when --duration-s is unset.")
    parser.add_argument(
        "--duration-s",
        type=float,
        default=None,
        help="Optional duration in seconds (e.g. 3600 for 1h).",
    )
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--model-override",
        action="append",
        default=[],
        help="Override model for a feature as feature=model (e.g. support-reply=bedrock-nova-micro).",
    )
    parser.add_argument("--out-jsonl", type=Path, default=None, help="Optional JSONL output path.")
    parser.add_argument("--timeout-s", type=float, default=60.0)
    args = parser.parse_args(argv)

    _load_env_file(args.keys_env)
    base_url = args.base_url or os.environ.get("LITELLM_BASE_URL") or "http://127.0.0.1:4000"

    feature_keys: dict[str, str] = {}
    missing: list[str] = []
    for fname, fcfg in FEATURES.items():
        val = os.environ.get(fcfg.key_env_var, "").strip()
        if not val:
            missing.append(fcfg.key_env_var)
        else:
            feature_keys[fname] = val
    if missing:
        print(f"ERROR: Missing feature key env var(s): {', '.join(missing)}", file=sys.stderr)
        return 2

    overrides: dict[str, str] = {}
    for item in args.model_override:
        if "=" not in item:
            raise SystemExit(f"Invalid --model-override {item!r}; expected feature=model")
        k, v = item.split("=", 1)
        overrides[k.strip()] = v.strip()

    records = run_workload(
        base_url=base_url,
        feature_keys=feature_keys,
        mode=args.mode,
        num_requests=args.requests,
        duration_s=args.duration_s,
        concurrency=args.concurrency,
        seed=args.seed,
        model_overrides=overrides,
        out_jsonl=args.out_jsonl,
        timeout_s=args.timeout_s,
    )
    print(render_demo_summary(records))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
