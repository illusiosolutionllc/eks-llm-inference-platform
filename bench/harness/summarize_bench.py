#!/usr/bin/env python3
"""Aggregate Benchmark #0+ raw JSON results into median/min-max tables, check >10% spread,
emit bench/results/MANIFEST.sha256, and compute GPU-only & fully loaded costs via costmodel.

Per bench/METHOD.md:
- Every setting is reported as median and min-max across its 3 trials (NEVER average p95s).
- Any setting whose 3 trials spread > 10% (`(max - min) / median > 0.10`) on output
  throughput, request goodput, p95 TTFT, or p95 TPOT is flagged for rerun.
- Headline metric: cost per 1M output tokens at the highest goodput that meets both p95 bounds.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(ROOT_DIR / "costmodel" / "src"))

from costmodel.model import (
    DEFAULT_UTILISATIONS,
    ClusterOverhead,
    cost_per_1m_output_tokens,
    cost_per_request,
)
from validate_result import RERUN_SPREAD_THRESHOLD, summarize_trials, validate_result

# Default EKS non-GPU cluster overhead (us-east-1: EKS $0.10 + 2x t3.medium $0.0832 + NAT $0.045 + EBS/xfer $0.025)
DEFAULT_OVERHEAD = ClusterOverhead(
    eks_control_plane_usd_hr=0.1000,
    system_nodes_usd_hr=0.0832,
    nat_gateway_usd_hr=0.0450,
    ebs_usd_hr=0.0150,
    data_transfer_usd_hr=0.0100,
)


def _setting_key(rec: dict[str, Any]) -> tuple[str, str, str, str, str]:
    pv = rec["provenance"]
    w = rec["workload"]
    if w["load_mode"] == "closed_loop":
        load_str = f"c={w['max_concurrency']}"
    elif w["load_mode"] == "open_loop_poisson":
        load_str = f"rate={w['request_rate_rps']}rps"
    else:
        load_str = f"ramp={w['ramp_up_start_rps']}..{w['ramp_up_end_rps']}rps"
    return (pv["instance_type"], pv["model_id"], w["name"], w["load_mode"], load_str)


def _sort_key_setting(key: tuple[str, str, str, str, str]) -> tuple[str, str, str, str, float]:
    inst, model, wl, mode, load_str = key
    num = 0.0
    if load_str.startswith("c="):
        num = float(load_str[2:])
    elif load_str.startswith("rate="):
        num = float(load_str[5:-3])
    return (inst, model, wl, mode, num)


def aggregate_runs(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate all records and aggregate active (non-superseded) ok trials per setting."""
    for rec in records:
        validate_result(rec)

    grouped: dict[tuple[str, str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        if rec.get("superseded_by"):
            continue
        grouped[_setting_key(rec)].append(rec)

    summaries: list[dict[str, Any]] = []
    for key in sorted(grouped, key=_sort_key_setting):
        inst, model, wl, mode, load_str = key
        trials = sorted(grouped[key], key=lambda r: r["workload"]["trial_index"])
        ok_trials = [t for t in trials if t["outcome"] == "ok" and t.get("metrics") is not None]
        failed_trials = [t for t in trials if t["outcome"] != "ok"]

        def _stat(vals: list[float]) -> dict[str, float | bool]:
            if len(vals) >= 3:
                return summarize_trials(vals)
            med = float(statistics.median(vals))
            lo, hi = float(min(vals)), float(max(vals))
            spread = ((hi - lo) / med) if med > 0 else 0.0
            return {
                "median": med,
                "min": lo,
                "max": hi,
                "relative_spread": spread,
                "needs_rerun": spread > RERUN_SPREAD_THRESHOLD,
            }

        if not ok_trials:
            summaries.append(
                {
                    "instance_type": inst,
                    "model_id": model,
                    "workload": wl,
                    "load_mode": mode,
                    "load_setting": load_str,
                    "ok_count": 0,
                    "failed_count": len(failed_trials),
                    "needs_rerun": True,
                    "meets_p95_targets": False,
                    "run_ids": [t["run_id"] for t in trials],
                }
            )
            continue

        out_tok = _stat([t["metrics"]["output_throughput_tok_s"] for t in ok_trials])
        req_thru = _stat([t["metrics"]["request_throughput_rps"] for t in ok_trials])
        req_good = _stat([t["metrics"]["request_goodput_rps"] for t in ok_trials])
        ttft_p50 = _stat([t["metrics"]["ttft_ms"]["p50"] for t in ok_trials])
        ttft_p95 = _stat([t["metrics"]["ttft_ms"]["p95"] for t in ok_trials])
        tpot_p50 = _stat([t["metrics"]["tpot_ms"]["p50"] for t in ok_trials])
        tpot_p95 = _stat([t["metrics"]["tpot_ms"]["p95"] for t in ok_trials])

        targets = ok_trials[0]["workload"]["goodput_targets_ms"]
        meets_p95 = (
            float(ttft_p95["median"]) <= targets["ttft"]
            and float(tpot_p95["median"]) <= targets["tpot"]
        )
        needs_rerun = any(
            bool(s["needs_rerun"]) for s in (out_tok, req_good, ttft_p95, tpot_p95)
        ) or len(ok_trials) < 3

        spot_prices = [t["prices"]["spot_price_start_usd_hr"] for t in ok_trials]
        od_prices = [t["prices"]["on_demand_price_usd_hr"] for t in ok_trials]
        cap_types = sorted({t["provenance"]["capacity_type"] for t in ok_trials})
        spot_interrupts = sum(t["spot_events"]["interruptions"] for t in trials)
        spot_ice = sum(t["spot_events"]["insufficient_capacity_failures"] for t in trials)
        spot_redone_min = sum(t["spot_events"]["minutes_of_work_redone"] for t in trials)

        summaries.append(
            {
                "instance_type": inst,
                "model_id": model,
                "workload": wl,
                "output_tokens": int(ok_trials[0]["workload"]["output_tokens"]),
                "load_mode": mode,
                "load_setting": load_str,
                "capacity_types": cap_types,
                "ok_count": len(ok_trials),
                "failed_count": len(failed_trials),
                "output_tok_s": out_tok,
                "request_throughput_rps": req_thru,
                "request_goodput_rps": req_good,
                "ttft_p50_ms": ttft_p50,
                "ttft_p95_ms": ttft_p95,
                "tpot_p50_ms": tpot_p50,
                "tpot_p95_ms": tpot_p95,
                "targets_ms": targets,
                "meets_p95_targets": meets_p95,
                "needs_rerun": needs_rerun,
                "spot_price_median_usd_hr": float(statistics.median(spot_prices)),
                "on_demand_price_usd_hr": float(statistics.median(od_prices)),
                "spot_interruptions": spot_interrupts,
                "spot_ice_failures": spot_ice,
                "spot_minutes_redone": spot_redone_min,
                "run_ids": [t["run_id"] for t in ok_trials],
            }
        )
    return summaries


def find_headline_operating_points(
    summaries: list[dict[str, Any]],
    *,
    load_mode: str | None = None,
) -> list[dict[str, Any]]:
    """Return the highest SLA-compliant goodput operating point per (instance_type, model_id, workload, load_mode).

    When ``load_mode`` is provided, only settings matching that mode are considered so closed-loop
    and open-loop results are never mixed in a single headline table.
    """
    best: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for row in summaries:
        if not row.get("meets_p95_targets") or row.get("ok_count", 0) == 0:
            continue
        if load_mode is not None and row["load_mode"] != load_mode:
            continue
        k = (row["instance_type"], row["model_id"], row["workload"], row["load_mode"])
        prev = best.get(k)
        if prev is None or float(row["request_goodput_rps"]["median"]) > float(
            prev["request_goodput_rps"]["median"]
        ):
            best[k] = row
    return [best[k] for k in sorted(best)]


def _fmt_med_range(stat: dict[str, float | bool], decimals: int = 1) -> str:
    return f"{stat['median']:.{decimals}f} ({stat['min']:.{decimals}f}–{stat['max']:.{decimals}f})"


def _render_headline_table(
    *,
    headlines: list[dict[str, Any]],
    overhead: ClusterOverhead,
) -> list[str]:
    table_lines: list[str] = [
        (
            "| Instance | Workload | Best SLA Setting | Actual Cap | Price Basis | Hourly | "
            "Goodput Out Tok/s | Goodput rps | Line | $/1M Out @100% / @50% / @20% | Cost/Req @100% / @50% / @20% |"
        ),
        "| --- | --- | --- | --- | --- | ---: | ---: | ---: | --- | ---: | ---: |",
    ]
    for row in headlines:
        actual_cap = row["capacity_types"][0] if len(row["capacity_types"]) == 1 else "/".join(row["capacity_types"])
        good_rps = float(row["request_goodput_rps"]["median"])
        good_out_tok_s = good_rps * float(row["output_tokens"])
        price_bases = (
            ("Spot", float(row["spot_price_median_usd_hr"])),
            ("On-Demand", float(row["on_demand_price_usd_hr"])),
        )
        for price_label, gpu_hr in price_bases:
            full_hr = gpu_hr + overhead.total_usd_hr
            for line_label, hr in (("GPU only", gpu_hr), ("Fully loaded (1 GPU)", full_hr)):
                c1m = " / ".join(
                    f"${cost_per_1m_output_tokens(hr, good_out_tok_s, u):.3f}" for u in DEFAULT_UTILISATIONS
                )
                cpr = " / ".join(
                    f"${cost_per_request(hr, good_rps, u):.6f}" for u in DEFAULT_UTILISATIONS
                )
                table_lines.append(
                    f"| `{row['instance_type']}` | `{row['workload']}` | `{row['load_setting']}` | {actual_cap} | "
                    f"{price_label} | ${hr:.4f}/hr | {good_out_tok_s:.1f} | {good_rps:.2f} | {line_label} | {c1m} | {cpr} |"
                )
    return table_lines


def render_benchmark_markdown(
    *,
    title: str,
    summaries: list[dict[str, Any]],
    results_rel_dir: str,
    overhead: ClusterOverhead = DEFAULT_OVERHEAD,
    all_records: list[dict[str, Any]] | None = None,
) -> str:
    lines: list[str] = [
        f"# {title}",
        "",
        f"> Raw immutable JSON files: `{results_rel_dir}/` (checksummed in `bench/results/MANIFEST.sha256`).",
        "> Every setting is reported as **median (min–max)** across its 3 trials — never an average of p95s.",
        "> Cost inputs use **goodput at the p95 latency targets** (never raw throughput).",
        (
            f"> Fixed non-GPU cluster overhead (`${overhead.total_usd_hr:.4f}/hr`: EKS control plane "
            f"`${overhead.eks_control_plane_usd_hr:.4f}` + 2x `t3.medium` system nodes "
            f"`${overhead.system_nodes_usd_hr:.4f}` + NAT gateway `${overhead.nat_gateway_usd_hr:.4f}` "
            f"+ EBS `${overhead.ebs_usd_hr:.4f}` + transfer `${overhead.data_transfer_usd_hr:.4f}`) "
            "is **charged in full to one GPU** (single-GPU cluster baseline; multi-GPU deployments amortize this fixed cost across `N` GPUs)."
        ),
        (
            "> Closed-loop and open-loop Poisson results are reported in **separate tables** (never mixed in one 'best' row). "
            "Each instance is evaluated at **both its recorded day-of-run Spot price and On-Demand price**, with `Actual Cap` noting which purchase type ran on AWS."
        ),
        "",
    ]

    closed_headlines = find_headline_operating_points(summaries, load_mode="closed_loop")
    open_headlines = find_headline_operating_points(summaries, load_mode="open_loop_poisson")

    lines.extend(
        [
            "## 1A. Closed-Loop Headline Cost at Highest SLA-Compliant Goodput (`closed_loop`)",
            "",
        ]
    )
    if closed_headlines:
        lines.extend(_render_headline_table(headlines=closed_headlines, overhead=overhead))
    else:
        lines.append("_No SLA-compliant closed-loop settings recorded._")

    if open_headlines:
        lines.extend(
            [
                "",
                "## 1B. Open-Loop Poisson Headline Cost at Highest SLA-Compliant Goodput (`open_loop_poisson`, `burstiness=1.0`)",
                "",
            ]
        )
        lines.extend(_render_headline_table(headlines=open_headlines, overhead=overhead))

    lines.extend(
        [
            "",
            "## 2. Full Sweep Results — Median (Min–Max)",
            "",
            (
                "| Instance | Workload | Mode / Setting | Trials (ok/fail) | Cap | Out Tok/s | Goodput (rps) | "
                "p95 TTFT (ms) | p95 TPOT (ms) | SLA Met | Rerun (>10%)? | Spot (Int / ICE) |"
            ),
            "| --- | --- | --- | :---: | --- | ---: | ---: | ---: | ---: | :---: | :---: | :---: |",
        ]
    )
    for row in summaries:
        if row["ok_count"] == 0:
            lines.append(
                f"| `{row['instance_type']}` | `{row['workload']}` | `{row['load_mode']}` `{row['load_setting']}` | "
                f"0/{row['failed_count']} | — | — | — | — | — | No | YES | — |"
            )
            continue
        cap = "/".join(row["capacity_types"])
        sla = "Yes" if row["meets_p95_targets"] else "No"
        rerun = "**YES**" if row["needs_rerun"] else "No"
        lines.append(
            f"| `{row['instance_type']}` | `{row['workload']}` | `{row['load_mode']}` `{row['load_setting']}` | "
            f"{row['ok_count']}/{row['failed_count']} | {cap} | "
            f"{_fmt_med_range(row['output_tok_s'], 1)} | {_fmt_med_range(row['request_goodput_rps'], 2)} | "
            f"{_fmt_med_range(row['ttft_p95_ms'], 1)} | {_fmt_med_range(row['tpot_p95_ms'], 2)} | "
            f"{sla} | {rerun} | {row['spot_interruptions']} / {row['spot_ice_failures']} |"
        )
    lines.append("")

    if all_records is not None:
        total_int = sum(r["spot_events"]["interruptions"] for r in all_records)
        total_ice = sum(r["spot_events"]["insufficient_capacity_failures"] for r in all_records)
        total_redone = sum(r["spot_events"]["minutes_of_work_redone"] for r in all_records)
        flagged = [
            r
            for r in all_records
            if r["outcome"] != "ok"
            or r.get("superseded_by")
            or r["spot_events"]["interruptions"] > 0
            or r["spot_events"]["insufficient_capacity_failures"] > 0
        ]
        lines.extend(
            [
                "## 3. Spot Events & Superseded / Interrupted Audit Log",
                "",
                (
                    f"- **Total raw JSON files recorded:** {len(all_records)} "
                    f"(active in tables above: {sum(1 for r in all_records if not r.get('superseded_by'))}, "
                    f"superseded: {sum(1 for r in all_records if r.get('superseded_by'))})"
                ),
                f"- **Spot interruptions:** {total_int}",
                f"- **Spot insufficient-capacity / quota launch failures:** {total_ice}",
                f"- **Minutes of benchmark work redone:** {total_redone:.2f} min",
                "",
            ]
        )
        if flagged:
            lines.extend(
                [
                    "| Run ID | Instance | Cap | Outcome | Superseded By | Spot Int / ICE / Redone (min) | Notes |",
                    "| --- | --- | --- | --- | --- | :---: | --- |",
                ]
            )
            for r in flagged:
                se = r["spot_events"]
                note = (r.get("failure_reason") or "Superseded by clean 3-trial rerun").replace("|", "/")
                sup = f"`{r['superseded_by']}`" if r.get("superseded_by") else "—"
                lines.append(
                    f"| `{r['run_id']}` | `{r['provenance']['instance_type']}` | "
                    f"{r['provenance']['capacity_type']} | `{r['outcome']}` | {sup} | "
                    f"{se['interruptions']} / {se['insufficient_capacity_failures']} / "
                    f"{se['minutes_of_work_redone']:.2f} | {note} |"
                )
            lines.append("")

    return "\n".join(lines)


def write_manifest_sha256(results_root: Path) -> Path:
    """Write deterministic SHA-256 manifest for every raw JSON under bench/results/."""
    manifest_path = results_root / "MANIFEST.sha256"
    json_files = sorted(
        (p for p in results_root.rglob("*.json") if p.is_file()),
        key=lambda p: p.relative_to(ROOT_DIR).as_posix(),
    )
    manifest_lines: list[str] = []
    for p in json_files:
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        rel = p.relative_to(ROOT_DIR).as_posix()
        manifest_lines.append(f"{digest}  {rel}")
    manifest_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    return manifest_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Aggregate serving benchmark raw JSONs and emit MANIFEST.sha256.")
    parser.add_argument("results_dir", type=Path, help="Directory of raw serving benchmark JSON files.")
    parser.add_argument("--title", default="Benchmark #0 Report (`bench/benchmark-0.md`)")
    parser.add_argument("--out-md", type=Path, default=None, help="Optional Markdown report output path.")
    parser.add_argument(
        "--update-manifest",
        action="store_true",
        help="Regenerate bench/results/MANIFEST.sha256 covering all raw JSONs under bench/results/.",
    )
    args = parser.parse_args(argv)

    res_dir = args.results_dir if args.results_dir.is_absolute() else (ROOT_DIR / args.results_dir)
    files = sorted(res_dir.glob("*.json"))
    if not files:
        raise SystemExit(f"No JSON files found in {res_dir}")
    records = [json.loads(p.read_text(encoding="utf-8")) for p in files]
    summaries = aggregate_runs(records)

    rel_dir = res_dir.relative_to(ROOT_DIR).as_posix()
    md = render_benchmark_markdown(
        title=args.title,
        summaries=summaries,
        results_rel_dir=rel_dir,
        all_records=records,
    )

    if args.out_md is not None:
        out_md = args.out_md if args.out_md.is_absolute() else (ROOT_DIR / args.out_md)
        out_md.write_text(md, encoding="utf-8")
        print(f"Wrote {out_md.relative_to(ROOT_DIR)} ({len(records)} raw JSONs, {len(summaries)} settings).")
    else:
        print(md)

    reruns = [s for s in summaries if s["needs_rerun"]]
    if reruns:
        print(f"WARNING: {len(reruns)} setting(s) flagged for rerun (>10% spread or <3 ok trials):", file=sys.stderr)
        for s in reruns:
            print(f"  - {s['instance_type']} {s['workload']} {s['load_setting']}", file=sys.stderr)

    if args.update_manifest:
        mpath = write_manifest_sha256(ROOT_DIR / "bench" / "results")
        print(f"Updated {mpath.relative_to(ROOT_DIR)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
