"""Self-hosted LLM inference vs. API unit economics package (`costmodel`)."""

from .model import (
    DEFAULT_UTILISATIONS,
    ClusterOverhead,
    FeatureInput,
    FeatureReport,
    UtilisationPoint,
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

__all__ = [
    "DEFAULT_UTILISATIONS",
    "ClusterOverhead",
    "FeatureInput",
    "FeatureReport",
    "UtilisationPoint",
    "api_cost_per_request",
    "break_even_utilisation",
    "cost_per_1m_output_tokens",
    "cost_per_request",
    "evaluate_feature",
    "feature_margin",
    "load_inputs_csv",
    "render_csv",
    "render_markdown",
]
