"""Core unit economics formulas for self-hosted LLM inference vs. API pricing.

Rules (per bench/METHOD.md and Dec 18 updates):
- Prices are ALWAYS caller-supplied inputs read on the day, never hard-coded constants.
- Throughput input is measured GOODPUT at the p95 latency targets, never raw throughput.
- Self-hosted cost per request = hourly_usd / (goodput_rps * 3600 * utilisation).
  Token counts * per-token price applies to external APIs only.
- Every self-hosted metric is reported in two lines — GPU-only and fully loaded
  (GPU + EKS control plane + system nodes + NAT gateway + EBS + data transfer) —
  at 100%, 50%, and 20% utilisation.
- API break-even compares cost per request on the identical workload against a
  similar-quality API model.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

DEFAULT_UTILISATIONS: tuple[float, ...] = (1.0, 0.5, 0.2)
HOURS_PER_MONTH = 730.0
SECONDS_PER_HOUR = 3600.0


@dataclass(frozen=True)
class ClusterOverhead:
    """Non-GPU hourly cluster overhead components (USD/hr, caller-supplied)."""

    eks_control_plane_usd_hr: float
    system_nodes_usd_hr: float
    nat_gateway_usd_hr: float
    ebs_usd_hr: float
    data_transfer_usd_hr: float

    def __post_init__(self) -> None:
        for name, val in asdict(self).items():
            if val < 0:
                raise ValueError(f"{name} must be >= 0, got {val}")

    @property
    def total_usd_hr(self) -> float:
        return (
            self.eks_control_plane_usd_hr
            + self.system_nodes_usd_hr
            + self.nat_gateway_usd_hr
            + self.ebs_usd_hr
            + self.data_transfer_usd_hr
        )


@dataclass(frozen=True)
class FeatureInput:
    """Single AI feature workload and day-of-run pricing inputs."""

    feature_name: str
    data_label: str  # e.g. "DEMO" or "measured-benchmark"
    monthly_requests: int
    input_tokens_per_request: int
    output_tokens_per_request: int
    revenue_per_request_usd: float
    gpu_instance_type: str
    gpu_purchase_type: str  # "spot" or "on-demand"
    gpu_hourly_usd: float
    overhead: ClusterOverhead
    goodput_rps: float  # requests/s meeting p95 targets
    goodput_output_tok_s: float  # output tokens/s meeting p95 targets
    api_model_name: str  # comparable-quality API model
    api_input_usd_per_1m_tokens: float
    api_output_usd_per_1m_tokens: float
    api_cache_hit_rate: float = 0.0
    api_cached_input_usd_per_1m_tokens: float | None = None

    def __post_init__(self) -> None:
        if not self.feature_name.strip():
            raise ValueError("feature_name cannot be empty")
        if self.monthly_requests < 0:
            raise ValueError(f"monthly_requests must be >= 0, got {self.monthly_requests}")
        if self.input_tokens_per_request < 0 or self.output_tokens_per_request <= 0:
            raise ValueError("input_tokens_per_request must be >= 0 and output_tokens_per_request > 0")
        if self.gpu_hourly_usd < 0:
            raise ValueError(f"gpu_hourly_usd must be >= 0, got {self.gpu_hourly_usd}")
        if self.goodput_rps <= 0 or self.goodput_output_tok_s <= 0:
            raise ValueError("goodput_rps and goodput_output_tok_s must be > 0 (SLA-compliant goodput)")
        if self.api_input_usd_per_1m_tokens < 0 or self.api_output_usd_per_1m_tokens < 0:
            raise ValueError("API token prices must be >= 0")
        if not (0.0 <= self.api_cache_hit_rate <= 1.0):
            raise ValueError(f"api_cache_hit_rate must be in [0, 1], got {self.api_cache_hit_rate}")
        if self.api_cached_input_usd_per_1m_tokens is not None and self.api_cached_input_usd_per_1m_tokens < 0:
            raise ValueError("api_cached_input_usd_per_1m_tokens must be >= 0")

    @property
    def fully_loaded_hourly_usd(self) -> float:
        return self.gpu_hourly_usd + self.overhead.total_usd_hr


@dataclass(frozen=True)
class UtilisationPoint:
    """Cost and margin metrics at one utilisation level for GPU-only and fully loaded lines."""

    utilisation: float
    gpu_only_cost_per_request_usd: float
    gpu_only_cost_per_1m_output_tokens_usd: float
    gpu_only_margin: float | None
    fully_loaded_cost_per_request_usd: float
    fully_loaded_cost_per_1m_output_tokens_usd: float
    fully_loaded_margin: float | None


@dataclass(frozen=True)
class FeatureReport:
    """Complete unit economics evaluation for one feature."""

    feature: FeatureInput
    api_cost_per_request_usd: float
    api_effective_cost_per_1m_output_tokens_usd: float
    api_margin: float | None
    api_monthly_cost_usd: float
    gpu_only_break_even_utilisation: float
    fully_loaded_break_even_utilisation: float
    gpu_only_break_even_monthly_requests: float
    fully_loaded_break_even_monthly_requests: float
    points: tuple[UtilisationPoint, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "feature_name": self.feature.feature_name,
            "data_label": self.feature.data_label,
            "gpu_instance_type": self.feature.gpu_instance_type,
            "gpu_purchase_type": self.feature.gpu_purchase_type,
            "gpu_hourly_usd": self.feature.gpu_hourly_usd,
            "cluster_overhead_hourly_usd": self.feature.overhead.total_usd_hr,
            "fully_loaded_hourly_usd": self.feature.fully_loaded_hourly_usd,
            "goodput_rps": self.feature.goodput_rps,
            "goodput_output_tok_s": self.feature.goodput_output_tok_s,
            "revenue_per_request_usd": self.feature.revenue_per_request_usd,
            "api_model_name": self.feature.api_model_name,
            "api_cost_per_request_usd": self.api_cost_per_request_usd,
            "api_effective_cost_per_1m_output_tokens_usd": self.api_effective_cost_per_1m_output_tokens_usd,
            "api_margin": self.api_margin,
            "api_monthly_cost_usd": self.api_monthly_cost_usd,
            "gpu_only_break_even_utilisation": self.gpu_only_break_even_utilisation,
            "fully_loaded_break_even_utilisation": self.fully_loaded_break_even_utilisation,
            "gpu_only_break_even_monthly_requests": self.gpu_only_break_even_monthly_requests,
            "fully_loaded_break_even_monthly_requests": self.fully_loaded_break_even_monthly_requests,
            "utilisation_points": [asdict(pt) for pt in self.points],
        }


def _validate_utilisation(utilisation: float) -> None:
    if utilisation < 0.0 or utilisation > 1.0:
        raise ValueError(f"utilisation must be in [0.0, 1.0], got {utilisation}")


def cost_per_1m_output_tokens(hourly_usd: float, output_tok_s_at_targets: float, utilisation: float) -> float:
    """Compute self-hosted USD per 1M output tokens at SLA-compliant goodput."""
    _validate_utilisation(utilisation)
    if hourly_usd < 0:
        raise ValueError(f"hourly_usd must be >= 0, got {hourly_usd}")
    if output_tok_s_at_targets <= 0:
        raise ValueError(f"output_tok_s_at_targets must be > 0, got {output_tok_s_at_targets}")
    if utilisation == 0.0:
        return math.inf
    return (hourly_usd / (output_tok_s_at_targets * SECONDS_PER_HOUR * utilisation)) * 1_000_000.0


def cost_per_request(hourly_usd: float, requests_per_s_at_targets: float, utilisation: float) -> float:
    """Compute self-hosted USD per request at SLA-compliant goodput (never token_count * price)."""
    _validate_utilisation(utilisation)
    if hourly_usd < 0:
        raise ValueError(f"hourly_usd must be >= 0, got {hourly_usd}")
    if requests_per_s_at_targets <= 0:
        raise ValueError(f"requests_per_s_at_targets must be > 0, got {requests_per_s_at_targets}")
    if utilisation == 0.0:
        return math.inf
    return hourly_usd / (requests_per_s_at_targets * SECONDS_PER_HOUR * utilisation)


def api_cost_per_request(
    *,
    input_tokens: int,
    output_tokens: int,
    input_usd_per_1m: float,
    output_usd_per_1m: float,
    cache_hit_rate: float = 0.0,
    cached_input_usd_per_1m: float | None = None,
) -> float:
    """Compute API USD per request from token counts and day-of-run API token prices."""
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("Token counts must be >= 0")
    if input_usd_per_1m < 0 or output_usd_per_1m < 0:
        raise ValueError("API prices must be >= 0")
    if not (0.0 <= cache_hit_rate <= 1.0):
        raise ValueError("cache_hit_rate must be in [0.0, 1.0]")
    cached_rate = input_usd_per_1m if cached_input_usd_per_1m is None else cached_input_usd_per_1m
    effective_in_price = (1.0 - cache_hit_rate) * input_usd_per_1m + cache_hit_rate * cached_rate
    return (input_tokens * effective_in_price + output_tokens * output_usd_per_1m) / 1_000_000.0


def feature_margin(revenue_per_request_usd: float, cost_per_request_usd: float) -> float | None:
    """Return gross margin fraction `(rev - cost) / rev`, or None if revenue == 0."""
    if revenue_per_request_usd < 0:
        raise ValueError(f"revenue_per_request_usd must be >= 0, got {revenue_per_request_usd}")
    if revenue_per_request_usd == 0.0:
        return None
    if math.isinf(cost_per_request_usd):
        return -math.inf
    return (revenue_per_request_usd - cost_per_request_usd) / revenue_per_request_usd


def break_even_utilisation(
    hourly_usd: float,
    requests_per_s_at_targets: float,
    api_req_cost_usd: float,
) -> float:
    """Return the utilisation where self-hosted cost/request equals API cost/request.

    Values > 1.0 mean self-hosting does not break even against the API even at 100% utilisation.
    """
    if hourly_usd < 0 or requests_per_s_at_targets <= 0:
        raise ValueError("hourly_usd must be >= 0 and requests_per_s_at_targets > 0")
    if api_req_cost_usd <= 0.0:
        return math.inf
    return hourly_usd / (requests_per_s_at_targets * SECONDS_PER_HOUR * api_req_cost_usd)


def evaluate_feature(
    feature: FeatureInput,
    utilisations: tuple[float, ...] = DEFAULT_UTILISATIONS,
) -> FeatureReport:
    """Evaluate self-hosted (GPU-only and fully loaded) vs. comparable API unit economics."""
    api_req_cost = api_cost_per_request(
        input_tokens=feature.input_tokens_per_request,
        output_tokens=feature.output_tokens_per_request,
        input_usd_per_1m=feature.api_input_usd_per_1m_tokens,
        output_usd_per_1m=feature.api_output_usd_per_1m_tokens,
        cache_hit_rate=feature.api_cache_hit_rate,
        cached_input_usd_per_1m=feature.api_cached_input_usd_per_1m_tokens,
    )
    api_eff_per_1m_out = (api_req_cost / feature.output_tokens_per_request) * 1_000_000.0
    api_mgn = feature_margin(feature.revenue_per_request_usd, api_req_cost)
    api_monthly = api_req_cost * feature.monthly_requests

    gpu_be_u = break_even_utilisation(feature.gpu_hourly_usd, feature.goodput_rps, api_req_cost)
    full_be_u = break_even_utilisation(feature.fully_loaded_hourly_usd, feature.goodput_rps, api_req_cost)
    max_monthly_reqs = feature.goodput_rps * SECONDS_PER_HOUR * HOURS_PER_MONTH
    gpu_be_reqs = gpu_be_u * max_monthly_reqs if math.isfinite(gpu_be_u) else math.inf
    full_be_reqs = full_be_u * max_monthly_reqs if math.isfinite(full_be_u) else math.inf

    points: list[UtilisationPoint] = []
    for u in utilisations:
        gpu_cpr = cost_per_request(feature.gpu_hourly_usd, feature.goodput_rps, u)
        gpu_c1m = cost_per_1m_output_tokens(feature.gpu_hourly_usd, feature.goodput_output_tok_s, u)
        full_cpr = cost_per_request(feature.fully_loaded_hourly_usd, feature.goodput_rps, u)
        full_c1m = cost_per_1m_output_tokens(feature.fully_loaded_hourly_usd, feature.goodput_output_tok_s, u)
        points.append(
            UtilisationPoint(
                utilisation=u,
                gpu_only_cost_per_request_usd=gpu_cpr,
                gpu_only_cost_per_1m_output_tokens_usd=gpu_c1m,
                gpu_only_margin=feature_margin(feature.revenue_per_request_usd, gpu_cpr),
                fully_loaded_cost_per_request_usd=full_cpr,
                fully_loaded_cost_per_1m_output_tokens_usd=full_c1m,
                fully_loaded_margin=feature_margin(feature.revenue_per_request_usd, full_cpr),
            )
        )

    return FeatureReport(
        feature=feature,
        api_cost_per_request_usd=api_req_cost,
        api_effective_cost_per_1m_output_tokens_usd=api_eff_per_1m_out,
        api_margin=api_mgn,
        api_monthly_cost_usd=api_monthly,
        gpu_only_break_even_utilisation=gpu_be_u,
        fully_loaded_break_even_utilisation=full_be_u,
        gpu_only_break_even_monthly_requests=gpu_be_reqs,
        fully_loaded_break_even_monthly_requests=full_be_reqs,
        points=tuple(points),
    )


def _opt_float(raw: str | None) -> float | None:
    if raw is None or not raw.strip():
        return None
    return float(raw.strip())


def load_inputs_csv(path: Path) -> list[FeatureInput]:
    """Load feature unit-economics rows from a CSV matching templates/inputs-template.csv."""
    rows: list[FeatureInput] = []
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            if not row or not (row.get("feature_name") or "").strip():
                continue
            overhead = ClusterOverhead(
                eks_control_plane_usd_hr=float(row["eks_control_plane_usd_hr"]),
                system_nodes_usd_hr=float(row["system_nodes_usd_hr"]),
                nat_gateway_usd_hr=float(row["nat_gateway_usd_hr"]),
                ebs_usd_hr=float(row["ebs_usd_hr"]),
                data_transfer_usd_hr=float(row["data_transfer_usd_hr"]),
            )
            goodput_rps = float(row["goodput_rps"])
            out_toks = int(row["output_tokens_per_request"])
            raw_out_tok_s = _opt_float(row.get("goodput_output_tok_s"))
            goodput_out_tok_s = raw_out_tok_s if raw_out_tok_s is not None else goodput_rps * out_toks

            rows.append(
                FeatureInput(
                    feature_name=row["feature_name"].strip(),
                    data_label=(row.get("data_label") or "UNLABELED").strip(),
                    monthly_requests=int(row["monthly_requests"]),
                    input_tokens_per_request=int(row["input_tokens_per_request"]),
                    output_tokens_per_request=out_toks,
                    revenue_per_request_usd=float(row["revenue_per_request_usd"]),
                    gpu_instance_type=row["gpu_instance_type"].strip(),
                    gpu_purchase_type=row["gpu_purchase_type"].strip(),
                    gpu_hourly_usd=float(row["gpu_hourly_usd"]),
                    overhead=overhead,
                    goodput_rps=goodput_rps,
                    goodput_output_tok_s=goodput_out_tok_s,
                    api_model_name=row["api_model_name"].strip(),
                    api_input_usd_per_1m_tokens=float(row["api_input_usd_per_1m_tokens"]),
                    api_output_usd_per_1m_tokens=float(row["api_output_usd_per_1m_tokens"]),
                    api_cache_hit_rate=float((row.get("api_cache_hit_rate") or "0").strip() or "0"),
                    api_cached_input_usd_per_1m_tokens=_opt_float(row.get("api_cached_input_usd_per_1m_tokens")),
                )
            )
    if not rows:
        raise ValueError(f"No feature rows found in {path}")
    return rows


def _fmt_usd(val: float, decimals: int = 6) -> str:
    if math.isinf(val):
        return "∞"
    return f"${val:.{decimals}f}"


def _fmt_pct(val: float | None) -> str:
    if val is None:
        return "n/a"
    if math.isinf(val):
        return "-∞%" if val < 0 else "∞%"
    return f"{val * 100.0:.1f}%"


def _fmt_be_util(val: float) -> str:
    if math.isinf(val):
        return "never"
    pct = val * 100.0
    if val > 1.0:
        return f"{pct:.1f}% (>100%: API cheaper)"
    return f"{pct:.1f}%"


def render_markdown(reports: list[FeatureReport]) -> str:
    """Render two-line (GPU-only and fully loaded) Markdown tables at 100%, 50%, 20% utilisation."""
    lines: list[str] = []
    labels = sorted({r.feature.data_label for r in reports})
    lines.append(f"# Unit Economics Summary ({', '.join(labels)})")
    lines.append("")
    lines.append(
        "Every self-hosted figure is shown on two lines — **GPU only** and **Fully loaded** "
        "(GPU + EKS control plane + system nodes + NAT gateway + EBS + data transfer) — "
        "at **100%**, **50%**, and **20%** utilisation, using SLA-compliant goodput."
    )
    lines.append("")
    lines.append(
        "| Feature | Line | GPU / API | Cost/Req @100% | Cost/Req @50% | Cost/Req @20% | "
        "$/1M Out @100% | $/1M Out @50% | $/1M Out @20% | Margin @100% / @50% / @20% | API Break-Even Util |"
    )
    lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")

    def _triple(
        pts: tuple[UtilisationPoint | None, UtilisationPoint | None, UtilisationPoint | None],
        getter,
    ) -> tuple[str, str, str]:
        return (
            getter(pts[0]) if pts[0] else "—",
            getter(pts[1]) if pts[1] else "—",
            getter(pts[2]) if pts[2] else "—",
        )

    for rep in reports:
        f = rep.feature
        by_u = {pt.utilisation: pt for pt in rep.points}
        pts = (by_u.get(1.0), by_u.get(0.5), by_u.get(0.2))

        g_cpr = _triple(pts, lambda p: _fmt_usd(p.gpu_only_cost_per_request_usd, 6))
        g_c1m = _triple(pts, lambda p: _fmt_usd(p.gpu_only_cost_per_1m_output_tokens_usd, 3))
        g_mgn = " / ".join(_triple(pts, lambda p: _fmt_pct(p.gpu_only_margin)))
        lines.append(
            f"| `{f.feature_name}` ({f.data_label}) | Self-hosted (GPU only) | "
            f"`{f.gpu_instance_type}` ({f.gpu_purchase_type}, ${f.gpu_hourly_usd:.4f}/hr) | "
            f"{g_cpr[0]} | {g_cpr[1]} | {g_cpr[2]} | {g_c1m[0]} | {g_c1m[1]} | {g_c1m[2]} | "
            f"{g_mgn} | {_fmt_be_util(rep.gpu_only_break_even_utilisation)} |"
        )

        fl_cpr = _triple(pts, lambda p: _fmt_usd(p.fully_loaded_cost_per_request_usd, 6))
        fl_c1m = _triple(pts, lambda p: _fmt_usd(p.fully_loaded_cost_per_1m_output_tokens_usd, 3))
        fl_mgn = " / ".join(_triple(pts, lambda p: _fmt_pct(p.fully_loaded_margin)))
        lines.append(
            f"| `{f.feature_name}` ({f.data_label}) | Self-hosted (Fully loaded) | "
            f"`{f.gpu_instance_type}` + overhead (${f.fully_loaded_hourly_usd:.4f}/hr) | "
            f"{fl_cpr[0]} | {fl_cpr[1]} | {fl_cpr[2]} | {fl_c1m[0]} | {fl_c1m[1]} | {fl_c1m[2]} | "
            f"{fl_mgn} | {_fmt_be_util(rep.fully_loaded_break_even_utilisation)} |"
        )

        api_cpr = _fmt_usd(rep.api_cost_per_request_usd, 6)
        api_c1m = _fmt_usd(rep.api_effective_cost_per_1m_output_tokens_usd, 3)
        api_mgn = _fmt_pct(rep.api_margin)
        lines.append(
            f"| `{f.feature_name}` ({f.data_label}) | Comparable API | "
            f"`{f.api_model_name}` (${f.api_input_usd_per_1m_tokens:.2f}/${f.api_output_usd_per_1m_tokens:.2f} per 1M) | "
            f"{api_cpr} | {api_cpr} | {api_cpr} | {api_c1m} | {api_c1m} | {api_c1m} | "
            f"{api_mgn} | baseline |"
        )
    lines.append("")
    return "\n".join(lines)


def render_csv(reports: list[FeatureReport]) -> str:
    """Render flat machine-readable CSV rows (GPU-only, fully loaded, and API lines per feature)."""
    buf = io.StringIO()
    fieldnames = [
        "feature_name",
        "data_label",
        "cost_line",
        "utilisation",
        "hourly_usd",
        "cost_per_request_usd",
        "cost_per_1m_output_tokens_usd",
        "revenue_per_request_usd",
        "margin",
        "api_break_even_utilisation",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for rep in reports:
        f = rep.feature
        for pt in rep.points:
            writer.writerow(
                {
                    "feature_name": f.feature_name,
                    "data_label": f.data_label,
                    "cost_line": "self_hosted_gpu_only",
                    "utilisation": pt.utilisation,
                    "hourly_usd": f.gpu_hourly_usd,
                    "cost_per_request_usd": pt.gpu_only_cost_per_request_usd,
                    "cost_per_1m_output_tokens_usd": pt.gpu_only_cost_per_1m_output_tokens_usd,
                    "revenue_per_request_usd": f.revenue_per_request_usd,
                    "margin": "" if pt.gpu_only_margin is None else pt.gpu_only_margin,
                    "api_break_even_utilisation": rep.gpu_only_break_even_utilisation,
                }
            )
            writer.writerow(
                {
                    "feature_name": f.feature_name,
                    "data_label": f.data_label,
                    "cost_line": "self_hosted_fully_loaded",
                    "utilisation": pt.utilisation,
                    "hourly_usd": f.fully_loaded_hourly_usd,
                    "cost_per_request_usd": pt.fully_loaded_cost_per_request_usd,
                    "cost_per_1m_output_tokens_usd": pt.fully_loaded_cost_per_1m_output_tokens_usd,
                    "revenue_per_request_usd": f.revenue_per_request_usd,
                    "margin": "" if pt.fully_loaded_margin is None else pt.fully_loaded_margin,
                    "api_break_even_utilisation": rep.fully_loaded_break_even_utilisation,
                }
            )
        writer.writerow(
            {
                "feature_name": f.feature_name,
                "data_label": f.data_label,
                "cost_line": f"api:{f.api_model_name}",
                "utilisation": "n/a",
                "hourly_usd": "",
                "cost_per_request_usd": rep.api_cost_per_request_usd,
                "cost_per_1m_output_tokens_usd": rep.api_effective_cost_per_1m_output_tokens_usd,
                "revenue_per_request_usd": f.revenue_per_request_usd,
                "margin": "" if rep.api_margin is None else rep.api_margin,
                "api_break_even_utilisation": "",
            }
        )
    return buf.getvalue()
