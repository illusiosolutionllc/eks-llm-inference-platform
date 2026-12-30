# Milestone 3.1–3.3 Live Verification Run Log (2026-12-30)

> **DATA LABEL: DEMO.** All SaaS customers (`demo-cust-001`..`demo-cust-015`), plans, prompts, and gateway spend numbers below come from the synthetic `demo-saas/` workload.

## 1. Environment & Versions Verified Live (`us-east-1`)

- **Cluster:** EKS `1.36` (`2× t3.medium` ON_DEMAND system nodes with `50 GiB` gp3 root volumes + `aws-ebs-csi-driver` managed addon via EKS Pod Identity) + Karpenter `1.15.4` + NVIDIA device plugin `0.20.2`.
- **GPU Node:** `gpu-spot-lg5z6` (`g6.2xlarge`, `1× NVIDIA L4 24 GiB`, **`spot`**, `us-east-1c`, `ami-06cbd68e90158f1e7`), provisioned to vLLM Ready in `6m 41s`.
- **Gateway (`namespace: gateway`):**
  - `ghcr.io/berriai/litellm:v1.116.0@sha256:3da50b8ad7c69c7188b1da1bde3c42f0b60d87abdf4d931a374e916dfc041c31`
  - `docker.io/library/postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325` (`10 GiB` encrypted `gp3` PVC via `aws-ebs-csi-driver`)
  - EKS Pod Identity role `eks-llm-inference-litellm-bedrock` scoped strictly to `bedrock:InvokeModel` / `bedrock:InvokeModelWithResponseStream` on `arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-micro-v1:0`.
- **Monitoring (`namespace: monitoring`):**
  - `prometheus-community/kube-prometheus-stack` `96.13.1` (all container images pinned by SHA-256 digest)
  - `gpu-helm-charts/dcgm-exporter` `4.10.0` (`nvcr.io/nvidia/k8s/dcgm-exporter@sha256:6cb85cec...`, custom profiling counters CSV)

## 2. Live Verification Results

### 2.1 Milestone 3.1 — LiteLLM Gateway (`make gateway-up`)

- Unauthenticated request to `/v1/chat/completions`: **rejected `HTTP 401`**.
- Virtual keys provisioned with budgets & rate limits:
  - `support-reply` (`$10.00` budget, `120 rpm`, `150,000 tpm`)
  - `summarise` (`$10.00` budget, `60 rpm`, `200,000 tpm`)
  - `classify` (`$5.00` budget, `240 rpm`, `100,000 tpm`)
- Authenticated Bedrock Converse call (`bedrock-nova-micro` via Pod Identity, zero static AWS keys): **`HTTP 200`** (`prompt_tokens=6`, `completion_tokens=2`, recorded in Postgres `LiteLLM_SpendLogs` as `end_user=demo-cust-001`, `spend=$0.00000049`).
- Prometheus `/metrics` check: returned `HTTP 401` unauthenticated and **`HTTP 200` (`90,761` bytes)** with `Authorization: Bearer <LITELLM_MASTER_KEY>`, exposing open-source `litellm_proxy_total_requests_metric_total` and `litellm_spend_metric_total` without an Enterprise license.

### 2.2 Milestone 3.2 — Synthetic `DEMO` SaaS Traffic (`demo-saas`)

Executed all 3 traffic modes plus a 24-request all-GPU burst through LiteLLM (`139` total rows recorded in Postgres `LiteLLM_SpendLogs`, `100%` `HTTP 200`):

- `normal` (`60` sessions): `60/60` `HTTP 200`, `0` retries, `0` duplicates (`support-reply` routed to live Spot `vllm-qwen-1.5b`, `summarise` & `classify` routed to Bedrock `bedrock-nova-micro`).
- `retry-storm` (`6` sessions × `5` attempts = `30` calls): `30/30` `HTTP 200`, `24` growing-context retries on `classify`.
- `duplicates` (`24` sessions): `24/24` `HTTP 200`, `12` duplicate prompt fingerprints.
- GPU burst (`24` sessions all on `vllm-qwen-1.5b`): `24/24` `HTTP 200`.

Live PostgreSQL `LiteLLM_SpendLogs` totals (`DATA LABEL: DEMO`):

| Feature (`api_key_alias`) | Requests | Prompt Tokens | Completion Tokens | Spend (USD, DEMO) |
| --- | ---: | ---: | ---: | ---: |
| `support-reply` | 58 | 39,151 | 9,280 | `$0.001525` |
| `summarise` | 30 | 12,674 | 3,740 | `$0.000899` |
| `classify` | 51 | 7,752 | 1,025 | `$0.000403` |

Top `DEMO` customers (`end_user` in `LiteLLM_SpendLogs`): `demo-cust-003` (`36` reqs, `$0.000861`), `demo-cust-001` (`46` reqs, `$0.000828`), `demo-cust-002` (`16` reqs, `$0.000284`), `demo-cust-011` (`8` reqs, `$0.000210`).

### 2.3 Milestone 3.3 — Prometheus, DCGM Profiling & Grafana Dashboard

- **Prometheus targets:** `dcgm-exporter` (`monitoring`), `vllm` (`inference`), and `litellm` (`gateway`, Bearer-authenticated) all verified **`health=up`**.
- **vLLM live metrics:** `TTFT p95 = 59.7 ms`, `running_max = 4`, `waiting_max = 0`, `kv_cache_usage_max = 0.25%`, `preemptions = 0`, **prefix-cache hit rate = `80.6%` (`25,344 / 29,623` on `support-reply`)**.
- **DCGM custom profiling counters (`NVIDIA L4`):** `DCGM_FI_PROF_SM_ACTIVE`, `DCGM_FI_PROF_PIPE_TENSOR_ACTIVE`, `DCGM_FI_PROF_DRAM_ACTIVE` (`0.00023` at idle), `DCGM_FI_DEV_POWER_USAGE` (`16.7 W` idle), `DCGM_FI_DEV_FB_USED`, `DCGM_FI_DEV_FB_FREE` (`22,563 MiB`), `DCGM_FI_DEV_GPU_UTIL`, `DCGM_FI_DEV_GPU_TEMP` (`37 C`) all actively scraped by Prometheus.
- **Grafana auto-provisioning & datasource health:**
  - `GET /api/dashboards/uid/eks-llm-platform-overview` → `HTTP 200` (`12` panels loaded from Git JSON).
  - `GET /api/datasources/uid/prometheus/health` → `HTTP 200` (`status: OK`).
  - `GET /api/datasources/uid/litellm-postgres/health` → `HTTP 200` (`Database Connection OK`).
  - Direct Grafana `/api/ds/query` against `litellm-postgres` returned `[['support-reply', 'summarise', 'classify'], [58, 30, 51], [0.001525, 0.000899, 0.000403]]`.

## 3. Production Issues Caught & Fixed Live

1. **LiteLLM `v1.116.0` `/metrics` Bearer auth:** `/metrics` returns `HTTP 401` unauthenticated by default and `HTTP 200` with `Authorization: Bearer <LITELLM_MASTER_KEY>`. Updated `ServiceMonitor/litellm` with `authorization.credentials` synced into `monitoring/litellm-metrics-auth`, and updated Grafana PromQL counters to match Prometheus's `_total` suffix.
2. **DCGM exporter `ServiceMonitor` `scrapeTimeout > interval`:** `dcgm-exporter` chart `4.10.0` defaults `scrapeTimeout: 25s`, causing Prometheus Operator to reject `interval: 15s` (`InvalidConfiguration`). Explicitly pinned `scrapeTimeout: 10s` and added an offline CI check in `scripts/validate-manifests.sh`.
3. **DCGM exporter embedded hostengine OOMKill at `384Mi`:** Profiling counter collection (`DCGM_FI_PROF_*`) caused `OOMKilled` (`Exit Code 137`) at `limits.memory: 384Mi`. Raised limits to `256Mi` request / `1Gi` limit (`0` restarts, `health=up`).
4. **Prometheus CR finalizer during `helm uninstall kube-prometheus-stack`:** Uninstalling `kube-prometheus-stack` removes the Prometheus Operator deployment concurrently with the `Prometheus` CR, causing `--wait` to hit its 5-minute timeout. Updated `scripts/down.sh` to delete `Prometheus` CRs before `helm uninstall kube-prometheus-stack`.

## 4. Teardown Verification (`$0/hr`)

- `make down && make leftovers` completed cleanly (`Apply complete! Resources: 0 added, 0 changed, 94 destroyed.`).
- The `10 GiB` encrypted `gp3` Postgres EBS volume was cleanly released via the PV wait loop in `scripts/down.sh`.
- `make leftovers` printed nothing and exited `0` (`$0/hr` AWS spend confirmed).
