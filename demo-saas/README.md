# `demo-saas` — Synthetic DEMO SaaS AI Traffic Generator

> **DATA LABEL: DEMO.** Every customer, plan, prompt, spend summary, and JSONL request log emitted by this package is synthetic **DEMO** data for testing the LiteLLM gateway, Grafana dashboards, and `ai-spend-checks`.

## Simulated SaaS Profile

- **15 synthetic `DEMO` customers** across **3 priced plans**:
  - `Enterprise` (`$799/mo`, 2 customers: `demo-cust-001`, `demo-cust-002`)
  - `Growth` (`$149/mo`, 5 customers: `demo-cust-003`..`demo-cust-007`)
  - `Starter` (`$29/mo`, 8 customers: `demo-cust-008`..`demo-cust-015`)
  - Traffic follows a heavy-tailed distribution where `demo-cust-001` (Enterprise) and `demo-cust-003` (heavy Growth account) generate ~50% of total requests.
- **3 AI features**, each authenticating with its own LiteLLM virtual key and passing `user: <customer_id>`:
  - `support-reply` — chatty customer-support replies carrying a shared policy system prompt (`vllm-qwen-1.5b` by default)
  - `summarise` — multi-paragraph document summarisation (`bedrock-nova-micro` by default)
  - `classify` — short JSON ticket classification on a retry-prone format-validation path (`bedrock-nova-micro` by default)

## Modes

- `normal` — steady realistic mix across all 3 features and 15 `DEMO` customers.
- `retry-storm` — injects strict JSON-format check failures on `classify` (and optionally `support-reply`), re-sending up to 5 attempts per session with growing error context (triggers `AISC-007` retry-storm detection).
- `duplicates` — sends repeated identical prompts across calls without application-level caching (triggers `AISC-008` duplicate-call detection).

## Usage

```bash
# Load ephemeral virtual keys created by `make gateway-up` (gitignored, chmod 600)
set -a && source .runtime/gateway-keys.env && set +a

# Run via kubectl port-forward (e.g., kubectl port-forward -n gateway svc/litellm 4000:4000)
uv run --project demo-saas demo-saas \
  --base-url http://127.0.0.1:4000 \
  --mode normal \
  --requests 60 \
  --concurrency 4 \
  --out-jsonl .runtime/demo-saas-normal.jsonl
```
