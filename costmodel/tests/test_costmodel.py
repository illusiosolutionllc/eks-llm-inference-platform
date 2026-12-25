"""Unit tests for costmodel calculations, edge cases (zero/low utilisation, negative margin), and CLI."""

from __future__ import annotations

import csv
import io
import json
import math
from pathlib import Path

import pytest
from costmodel.cli import main as cli_main

from costmodel import (
    ClusterOverhead,
    FeatureInput,
    api_cost_per_request,
    break_even_utilisation,
    cost_per_1m_output_tokens,
    cost_per_request,
    evaluate_feature,
    feature_margin,
    load_inputs_csv,
    render_csv,
    render_markdown,
)


def _sample_feature(
    *,
    revenue_per_request_usd: float = 0.0005,
    goodput_rps: float = 10.0,
    goodput_output_tok_s: float = 1280.0,
    gpu_hourly_usd: float = 0.8356,
) -> FeatureInput:
    return FeatureInput(
        feature_name="support-reply",
        data_label="DEMO",
        monthly_requests=1_000_000,
        input_tokens_per_request=128,
        output_tokens_per_request=128,
        revenue_per_request_usd=revenue_per_request_usd,
        gpu_instance_type="g5.2xlarge",
        gpu_purchase_type="spot",
        gpu_hourly_usd=gpu_hourly_usd,
        overhead=ClusterOverhead(
            eks_control_plane_usd_hr=0.10,
            system_nodes_usd_hr=0.0832,
            nat_gateway_usd_hr=0.045,
            ebs_usd_hr=0.015,
            data_transfer_usd_hr=0.01,
        ),
        goodput_rps=goodput_rps,
        goodput_output_tok_s=goodput_output_tok_s,
        api_model_name="comparable-small-api-demo",
        api_input_usd_per_1m_tokens=0.15,
        api_output_usd_per_1m_tokens=0.60,
    )


def test_exact_self_hosted_and_api_formulas():
    # Self-hosted cost per 1M output tokens: (hourly / (tok_s * 3600 * util)) * 1e6
    c1m_100 = cost_per_1m_output_tokens(1.0, 1000.0, 1.0)
    assert math.isclose(c1m_100, (1.0 / 3_600_000.0) * 1_000_000.0, rel_tol=1e-12)
    assert math.isclose(cost_per_1m_output_tokens(1.0, 1000.0, 0.5), c1m_100 * 2.0, rel_tol=1e-12)
    assert math.isclose(cost_per_1m_output_tokens(1.0, 1000.0, 0.2), c1m_100 * 5.0, rel_tol=1e-12)

    # Self-hosted cost per request: hourly / (rps * 3600 * util)
    cpr_100 = cost_per_request(0.72, 10.0, 1.0)
    assert math.isclose(cpr_100, 0.72 / 36_000.0, rel_tol=1e-12)
    assert math.isclose(cost_per_request(0.72, 10.0, 0.2), cpr_100 * 5.0, rel_tol=1e-12)

    # API cost per request (token counts * price applies to APIs only)
    api_cpr = api_cost_per_request(
        input_tokens=1000,
        output_tokens=200,
        input_usd_per_1m=0.15,
        output_usd_per_1m=0.60,
    )
    assert math.isclose(api_cpr, (1000 * 0.15 + 200 * 0.60) / 1_000_000.0, rel_tol=1e-12)

    # API prompt-cache discount
    api_cached = api_cost_per_request(
        input_tokens=1000,
        output_tokens=200,
        input_usd_per_1m=0.20,
        output_usd_per_1m=0.60,
        cache_hit_rate=0.5,
        cached_input_usd_per_1m=0.10,
    )
    assert math.isclose(api_cached, (1000 * 0.15 + 200 * 0.60) / 1_000_000.0, rel_tol=1e-12)


def test_zero_and_low_utilisation_edge_cases():
    feat = _sample_feature()
    rep = evaluate_feature(feat, utilisations=(1.0, 0.5, 0.2, 0.05, 0.0))
    by_u = {pt.utilisation: pt for pt in rep.points}

    # Zero utilisation -> infinite unit cost and -inf margin (never ZeroDivisionError)
    z = by_u[0.0]
    assert math.isinf(z.gpu_only_cost_per_request_usd)
    assert math.isinf(z.gpu_only_cost_per_1m_output_tokens_usd)
    assert math.isinf(z.fully_loaded_cost_per_request_usd)
    assert z.gpu_only_margin == -math.inf
    assert z.fully_loaded_margin == -math.inf

    # 5% utilisation costs 20x as much per request as 100% utilisation
    assert math.isclose(
        by_u[0.05].fully_loaded_cost_per_request_usd,
        by_u[1.0].fully_loaded_cost_per_request_usd * 20.0,
        rel_tol=1e-12,
    )
    # Fully loaded always exceeds GPU-only whenever cluster overhead > 0
    for u in (1.0, 0.5, 0.2, 0.05):
        assert by_u[u].fully_loaded_cost_per_request_usd > by_u[u].gpu_only_cost_per_request_usd


def test_negative_margin_feature():
    # Low revenue ($0.00003/req) turns negative margin at 20% utilisation (fully loaded cost ~$0.000151/req)
    feat = _sample_feature(revenue_per_request_usd=0.00003, goodput_rps=10.0, goodput_output_tok_s=1280.0)
    rep = evaluate_feature(feat)
    by_u = {pt.utilisation: pt for pt in rep.points}

    assert by_u[1.0].gpu_only_margin is not None and by_u[1.0].gpu_only_margin > 0.0
    assert by_u[0.2].gpu_only_margin is not None and by_u[0.2].gpu_only_margin < 0.0
    assert by_u[0.2].fully_loaded_margin is not None and by_u[0.2].fully_loaded_margin < 0.0
    assert math.isclose(feature_margin(0.0001, 0.00015) or 0.0, -0.5, rel_tol=1e-12)
    assert feature_margin(0.0, 0.0001) is None


def test_break_even_utilisation_self_host_vs_api():
    # Self-hosted $1.00/hr at 10 rps -> $1/36000 per req at 100%.
    # If API costs $1/18000 per req (2x as expensive at 100%), break-even is 50% utilisation.
    be = break_even_utilisation(1.0, 10.0, 1.0 / 18_000.0)
    assert math.isclose(be, 0.5, rel_tol=1e-12)

    # If API is cheaper even at 100% utilisation, break_even > 1.0
    be_api_wins = break_even_utilisation(1.0, 10.0, 1.0 / 72_000.0)
    assert math.isclose(be_api_wins, 2.0, rel_tol=1e-12)


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        cost_per_request(1.0, 10.0, -0.1)
    with pytest.raises(ValueError):
        cost_per_request(1.0, 10.0, 1.2)
    with pytest.raises(ValueError):
        cost_per_1m_output_tokens(1.0, 0.0, 0.5)
    with pytest.raises(ValueError):
        ClusterOverhead(-0.01, 0.0, 0.0, 0.0, 0.0)


def test_template_csv_and_cli_outputs(tmp_path: Path):
    template_csv = Path(__file__).resolve().parents[1] / "templates" / "inputs-template.csv"
    features = load_inputs_csv(template_csv)
    assert len(features) == 3
    assert [f.feature_name for f in features] == ["support-reply", "summarise", "classify"]
    assert all(f.data_label == "DEMO" for f in features)

    reports = [evaluate_feature(f) for f in features]
    md = render_markdown(reports)
    assert "Self-hosted (GPU only)" in md
    assert "Self-hosted (Fully loaded)" in md
    assert "Comparable API" in md
    assert "DEMO" in md

    csv_text = render_csv(reports)
    parsed_rows = list(csv.DictReader(io.StringIO(csv_text)))
    # Per feature: 3 utilisations * 2 self-hosted lines + 1 API line = 7 rows -> 21 total
    assert len(parsed_rows) == 21

    out_json = tmp_path / "out.json"
    rc = cli_main(["calc", str(template_csv), "--format", "json", "--out", str(out_json)])
    assert rc == 0
    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert len(loaded) == 3
    # Verify classify DEMO row exhibits negative margin at 20% utilisation (fully loaded)
    classify_row = next(r for r in loaded if r["feature_name"] == "classify")
    p20 = next(pt for pt in classify_row["utilisation_points"] if pt["utilisation"] == 0.2)
    assert p20["fully_loaded_margin"] < 0.0
