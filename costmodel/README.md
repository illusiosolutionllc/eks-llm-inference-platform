# `costmodel` — Self-Hosted GPU vs. API Unit Economics

Python unit economics calculator for Amazon EKS GPU inference vs. comparable-quality LLM APIs (Milestone 2.4 & 2.5).

## Rules & Formulas

All prices are **explicit caller-supplied inputs read on the day** — no prices are hard-coded in the package. Throughput inputs must be **measured SLA-compliant goodput** (requests/s and output tokens/s meeting the p95 TTFT/TPOT targets in [`bench/METHOD.md`](../bench/METHOD.md)), never raw throughput.

- **Cost per 1M output tokens (self-hosted):**
  $$\text{cost per 1M output tokens} = \frac{\text{hourly USD}}{\text{output tok/s at targets} \times 3600 \times \text{utilisation}} \times 10^6$$
- **Cost per request (self-hosted):**
  $$\text{self-hosted cost per request} = \frac{\text{hourly USD}}{\text{req/s at targets} \times 3600 \times \text{utilisation}}$$
  *(Token counts × per-token price applies to external APIs only.)*
- **Two lines per self-hosted figure:**
  1. **GPU only:** GPU hourly price (`spot` or `on-demand`)
  2. **Fully loaded:** GPU hourly price + EKS control plane + system nodes + NAT gateway + EBS + data transfer
  Evaluated at **100%**, **50%**, and **20%** utilisation.
- **API break-even:** Compares **cost per request on the identical workload** against a **similar-quality** API model.
- **Margin per feature:** `(revenue_per_request - cost_per_request) / revenue_per_request`.

## Usage (`costmodel calc`)

```bash
# Markdown two-line summary table (default: 100%, 50%, 20% utilisation)
uv run --project costmodel costmodel calc costmodel/templates/inputs-template.csv

# Machine-readable CSV or JSON output
uv run --project costmodel costmodel calc costmodel/templates/inputs-template.csv --format csv
uv run --project costmodel costmodel calc costmodel/templates/inputs-template.csv --format json

# Run unit tests
uv run --project costmodel --with pytest pytest -q costmodel/tests
```

## Files

- `templates/inputs-template.csv`: Spreadsheet-compatible input template (ships with three labeled `DEMO` example features).
- `examples/demo-features-example.md`: Generated example table for three made-up `DEMO` features (`support-reply`, `summarise`, `classify`).
