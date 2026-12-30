# eks-llm-inference-platform

> **Status: `v0` Benchmark #0 complete.** The benchmark method ([`bench/METHOD.md`](bench/METHOD.md)), EKS + Karpenter + vLLM platform stack, cold-start baseline ([`bench/cold-start.md`](bench/cold-start.md)), `costmodel/` calculator, and **Benchmark #0** ([`bench/benchmark-0.md`](bench/benchmark-0.md), `148` immutable raw JSONs checksummed in [`bench/results/MANIFEST.sha256`](bench/results/MANIFEST.sha256)) are published and tagged `v0`. Telemetry, gateway overhead, scale-from-zero, and cold-start optimizations follow in Milestones 3–6.

Reproducible, self-hosted LLM inference platform on Amazon EKS with Karpenter Spot-first GPU autoscaling, a digest-pinned vLLM Helm chart, and schema-validated serving & cold-start benchmarks.

## Key Documents

- **Benchmark Method (published before Benchmark #0):** [`bench/METHOD.md`](bench/METHOD.md)
  - Target instances: `g5.2xlarge` (1× NVIDIA A10G, 24 GiB) and `g6.2xlarge` (1× NVIDIA L4, 24 GiB), Spot-first with On-Demand fallback (`limits.cpu: "8"`).
  - Latency targets (p95, MLPerf Llama 3.1-8B bounds): `TTFT <= 500 ms` / `TPOT <= 30 ms` for `short-chat` (`128/128`) and `shared-prefix` (`1024+256/128`); `TTFT <= 2,000 ms` / `TPOT <= 100 ms` for `long-context` (`2048/256`).
  - Headline metric: cost per 1M output tokens at the highest goodput meeting p95 targets (reported GPU-only and fully loaded at 100%, 50%, and 20% utilisation).
  - Prompt & caching policy: unique prompts for uncached workloads, clean vLLM engine restart between cases, slim off-GPU client on `system` nodes.
- **Benchmark #0 Report (`v0`):** [`bench/benchmark-0.md`](bench/benchmark-0.md) (`Qwen/Qwen2.5-1.5B-Instruct` on `g5.2xlarge` A10G & `g6.2xlarge` L4 across `short-chat`, `shared-prefix`, and `long-context` in both closed-loop and open-loop Poisson; `148` raw JSONs under `bench/results/2026-12-29/`, checksummed in [`bench/results/MANIFEST.sha256`](bench/results/MANIFEST.sha256)).
- **Cold-Start Baseline:** [`bench/cold-start.md`](bench/cold-start.md) (measured `fresh-node` and `warm-node` baselines on `g5.xlarge`; raw JSON under `bench/results/cold-start/2026-12-21/`).
- **Published Claims Ledger:** [`bench/claims.yaml`](bench/claims.yaml) (every published number traced to immutable raw JSON `run_id`s verified against `MANIFEST.sha256`).
- **LiteLLM Gateway (`platform/addons/gateway/`):** [`docs/gateway.md`](docs/gateway.md) (digest-pinned LiteLLM `v1.116.0` + Postgres `17-alpine` on encrypted `gp3` PVC, single-model Bedrock Pod Identity IAM, per-feature virtual keys, verified Prometheus & FOCUS 1.5 audit).
- **Synthetic `DEMO` SaaS Traffic Generator (`demo-saas/`):** [`demo-saas/README.md`](demo-saas/README.md) (15 `DEMO` customers across 3 priced plans, 3 AI features, `normal` / `retry-storm` / `duplicates` modes).
- **Monitoring & Dashboards (`platform/addons/monitoring/`):** pinned `kube-prometheus-stack` `96.13.1`, `dcgm-exporter` `4.10.0` with profiling counters CSV (`SM`/`Tensor`/`DRAM` active + power/VRAM), vLLM & LiteLLM `ServiceMonitor`s, and Git-provisioned Grafana dashboard [`eks-llm-platform-overview.json`](platform/addons/monitoring/dashboards/eks-llm-platform-overview.json).
- **vLLM Helm Chart:** [`platform/charts/vllm/README.md`](platform/charts/vllm/README.md) (digest-pinned `vllm/vllm-openai:v0.35.0`).
- **Unit Economics (`costmodel/`):** [`costmodel/README.md`](costmodel/README.md), CLI `costmodel calc`, spreadsheet template [`costmodel/templates/inputs-template.csv`](costmodel/templates/inputs-template.csv), and 3-feature `DEMO` example [`costmodel/examples/demo-features-example.md`](costmodel/examples/demo-features-example.md).
- **Changelog:** [`CHANGELOG.md`](CHANGELOG.md).

## Baselines vs. Experiments

- **Baselines & Open Benchmarks:** [`bench/benchmark-0.md`](bench/benchmark-0.md) (`bench/results/2026-12-29/`) is the official `v0` Benchmark #0 dataset; [`bench/cold-start.md`](bench/cold-start.md) (`bench/results/cold-start/2026-12-21/`) is the measured cold-start baseline.
- **Experiments (not benchmarks):** Files under `bench/results/harness-test/`, `bench/results/cold-start-experiments/`, and `bench/results/spot-and-idle-experiments/` are explicitly labeled as **experiments, not benchmarks** (smoke tests, Spot placement/capacity probes, idle scale-down timing, and ECR-mirror single-variable tests).

## Repository Layout

```text
platform/
  terraform/           # Pinned VPC, EKS 1.36, 2x t3.medium system nodes, Karpenter IAM/SQS/Pod Identity
  karpenter/           # Karpenter 1.15.4 values, EC2NodeClass (al2023@v20261216), gpu-spot NodePool
  addons/              # Digest-pinned NVIDIA device plugin 0.20.2, LiteLLM gateway + Postgres, Prometheus/Grafana + DCGM
  charts/vllm/         # Own digest-pinned vLLM v0.35.0 Helm chart + per-instance values
bench/
  METHOD.md            # Locked benchmark methodology
  benchmark-0.md       # Official v0 Benchmark #0 report (g5.2xlarge & g6.2xlarge)
  cold-start.md        # Cold-start baseline measurements
  claims.yaml          # Claims-to-raw-file ledger (verified against MANIFEST.sha256)
  harness/             # Slim off-GPU client, make bench / cold-start drivers, schemas, unit tests
  results/             # Immutable raw JSON outputs (baseline + labeled experiment subdirectories)
costmodel/             # Self-hosted GPU vs. API unit economics package, CLI calculator, CSV template, tests
demo-saas/             # Synthetic DEMO SaaS traffic generator (3 features, 15 customers, 3 modes)
scripts/               # Approval-gated up.sh / down.sh, gateway-up.sh, monitoring-up.sh, leftovers.sh, validate-manifests.sh
docs/                  # Gateway audit (docs/gateway.md) and chronological run logs (docs/runs/)
```

## Quickstart (Lifecycle & Guardrails)

All cloud-provisioning commands are approval-gated and tear down to `$0/hr`:

```bash
cp .env.example .env         # set AWS_PROFILE and AWS_REGION (never commit .env)
make lint                    # offline: terraform, tflint, kubeconform, policy checks, ruff, pytest, shellcheck, gitleaks
make plan                    # read-only Terraform plan
make up                      # approval-gated EKS + Karpenter + EBS CSI + Bedrock Pod Identity + NVIDIA plugin (0 GPU nodes at idle)
make gateway-up              # deploy digest-pinned LiteLLM gateway + Postgres (gp3 PVC) & provision 3 feature keys
make monitoring-up           # deploy kube-prometheus-stack, DCGM profiling exporter, ServiceMonitors & Grafana dashboard
make demo-saas               # run synthetic DEMO SaaS workload (normal | retry-storm | duplicates) through LiteLLM
make cold-start              # reproduce cold-start baseline on g5.xlarge
make bench                   # run serving benchmark harness (see bench/METHOD.md)
make down && make leftovers  # ordered teardown (workloads -> NodePools -> 0 NodeClaims -> destroy) + zero-leftover check
```

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
