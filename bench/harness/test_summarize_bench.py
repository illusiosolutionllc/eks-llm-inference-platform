"""Unit tests for bench/harness/summarize_bench.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import summarize_bench as sb
from test_result_schema import _sample_ok_result


def _trial(
    *,
    inst: str,
    wl: str,
    conc: int,
    trial_idx: int,
    out_tok_s: float,
    goodput_rps: float,
    p95_ttft: float,
    p95_tpot: float,
    spot_price: float = 0.8356,
) -> dict:
    r = _sample_ok_result()
    r["run_id"] = f"20261229T10000{trial_idx}Z-{inst.replace('.', '')}-{wl}-c{conc}-t{trial_idx}"
    r["provenance"]["instance_type"] = inst
    r["provenance"]["capacity_type"] = "spot"
    r["workload"]["name"] = wl
    r["workload"]["max_concurrency"] = conc
    r["workload"]["trial_index"] = trial_idx
    r["workload"]["trial_count"] = 3
    r["prices"]["spot_price_start_usd_hr"] = spot_price
    r["prices"]["spot_price_end_usd_hr"] = spot_price
    r["metrics"]["output_throughput_tok_s"] = out_tok_s
    r["metrics"]["request_throughput_rps"] = out_tok_s / 128.0
    r["metrics"]["request_goodput_rps"] = goodput_rps
    r["metrics"]["ttft_ms"]["p95"] = p95_ttft
    r["metrics"]["tpot_ms"]["p95"] = p95_tpot
    targets = r["workload"]["goodput_targets_ms"]
    r["sla_evaluation"] = {
        "meets_p95_ttft": p95_ttft <= targets["ttft"],
        "meets_p95_tpot": p95_tpot <= targets["tpot"],
        "meets_all_p95_targets": p95_ttft <= targets["ttft"] and p95_tpot <= targets["tpot"],
    }
    return r


def test_aggregate_median_minmax_headline_and_rerun_detection():
    records = [
        # Stable c=32 meeting p95 targets
        _trial(inst="g5.2xlarge", wl="short-chat", conc=32, trial_idx=1, out_tok_s=2400, goodput_rps=18.5, p95_ttft=120, p95_tpot=14),
        _trial(inst="g5.2xlarge", wl="short-chat", conc=32, trial_idx=2, out_tok_s=2450, goodput_rps=19.0, p95_ttft=125, p95_tpot=14.2),
        _trial(inst="g5.2xlarge", wl="short-chat", conc=32, trial_idx=3, out_tok_s=2420, goodput_rps=18.8, p95_ttft=122, p95_tpot=14.1),
        # Higher throughput c=64 still meeting targets (should win headline!)
        _trial(inst="g5.2xlarge", wl="short-chat", conc=64, trial_idx=1, out_tok_s=3600, goodput_rps=28.0, p95_ttft=210, p95_tpot=20),
        _trial(inst="g5.2xlarge", wl="short-chat", conc=64, trial_idx=2, out_tok_s=3650, goodput_rps=28.4, p95_ttft=215, p95_tpot=20.2),
        _trial(inst="g5.2xlarge", wl="short-chat", conc=64, trial_idx=3, out_tok_s=3620, goodput_rps=28.2, p95_ttft=212, p95_tpot=20.1),
        # Noisy c=128 exceeding TTFT target & >10% spread
        _trial(inst="g5.2xlarge", wl="short-chat", conc=128, trial_idx=1, out_tok_s=4100, goodput_rps=12.0, p95_ttft=620, p95_tpot=29),
        _trial(inst="g5.2xlarge", wl="short-chat", conc=128, trial_idx=2, out_tok_s=4200, goodput_rps=15.0, p95_ttft=700, p95_tpot=31),
        _trial(inst="g5.2xlarge", wl="short-chat", conc=128, trial_idx=3, out_tok_s=4150, goodput_rps=13.5, p95_ttft=650, p95_tpot=30),
    ]
    summaries = sb.aggregate_runs(records)
    assert len(summaries) == 3
    by_c = {s["load_setting"]: s for s in summaries}
    assert by_c["c=32"]["needs_rerun"] is False
    assert by_c["c=64"]["needs_rerun"] is False
    assert by_c["c=128"]["needs_rerun"] is True
    assert by_c["c=128"]["meets_p95_targets"] is False

    headlines = sb.find_headline_operating_points(summaries)
    assert len(headlines) == 1
    assert headlines[0]["load_setting"] == "c=64"

    md = sb.render_benchmark_markdown(
        title="Benchmark #0",
        summaries=summaries,
        results_rel_dir="bench/results/2026-12-29",
    )
    assert "GPU only" in md
    assert "Fully loaded (1 GPU)" in md
    assert "| Spot |" in md
    assert "| On-Demand |" in md
    assert "## 1A. Closed-Loop Headline" in md
    assert "`c=64`" in md
    assert "**YES**" in md


def test_write_manifest_sha256(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(sb, "ROOT_DIR", tmp_path)
    res_dir = tmp_path / "bench" / "results" / "2026-12-29"
    res_dir.mkdir(parents=True)
    f1 = res_dir / "a.json"
    f2 = res_dir / "b.json"
    f1.write_text(json.dumps({"a": 1}), encoding="utf-8")
    f2.write_text(json.dumps({"b": 2}), encoding="utf-8")

    manifest = sb.write_manifest_sha256(tmp_path / "bench" / "results")
    lines = manifest.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert lines[0].endswith("  bench/results/2026-12-29/a.json")
    assert lines[1].endswith("  bench/results/2026-12-29/b.json")
