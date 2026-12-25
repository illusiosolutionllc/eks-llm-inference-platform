# eks-llm-inference-platform

> **Status: In progress.** The benchmark method ([`bench/METHOD.md`](bench/METHOD.md)), EKS + Karpenter + vLLM platform stack, and cold-start baseline ([`bench/cold-start.md`](bench/cold-start.md)) are in place. Official serving benchmark runs (Benchmark #0, telemetry, cost model, scale-from-zero, and cold-start optimizations) are in active development.

Reproducible, self-hosted LLM inference platform on Amazon EKS with Karpenter Spot-first GPU autoscaling, a digest-pinned vLLM Helm chart, and schema-validated serving & cold-start benchmarks.

## Key Documents

- **Benchmark Method (published before Benchmark #0):** [`bench/METHOD.md`](bench/METHOD.md)
  - Target instances: `g5.2xlarge` (1× NVIDIA A10G, 24 GiB) and `g6.2xlarge` (1× NVIDIA L4, 24 GiB), Spot-first with On-Demand fallback (`limits.cpu: "8"`).
  - Latency targets (p95, MLPerf Llama 3.1-8B bounds): `TTFT <= 500 ms` / `TPOT <= 30 ms` for `short-chat` (`128/128`) and `shared-prefix` (`1024+256/128`); `TTFT <= 2,000 ms` / `TPOT <= 100 ms` for `long-context` (`2048/256`).
  - Headline metric: cost per 1M output tokens at the highest goodput meeting p95 targets (reported GPU-only and fully loaded at 100%, 50%, and 20% utilisation).
  - Prompt & caching policy: unique prompts for uncached workloads, clean vLLM engine restart between cases, slim off-GPU client on `system` nodes.
- **Cold-Start Baseline:** [`bench/cold-start.md`](bench/cold-start.md) (measured `fresh-node` and `warm-node` baselines on `g5.xlarge`; raw JSON under `bench/results/cold-start/2026-12-21/`).
- **Published Claims Ledger:** [`bench/claims.yaml`](bench/claims.yaml) (empty until Benchmark #0 is tagged).
- **vLLM Helm Chart:** [`platform/charts/vllm/README.md`](platform/charts/vllm/README.md) (digest-pinned `vllm/vllm-openai:v0.35.0`).
- **Unit Economics (`costmodel/`):** [`costmodel/README.md`](costmodel/README.md), CLI `costmodel calc`, spreadsheet template [`costmodel/templates/inputs-template.csv`](costmodel/templates/inputs-template.csv), and 3-feature `DEMO` example [`costmodel/examples/demo-features-example.md`](costmodel/examples/demo-features-example.md).
- **Changelog:** [`CHANGELOG.md`](CHANGELOG.md).

## Baselines vs. Experiments

- **Baseline:** [`bench/cold-start.md`](bench/cold-start.md) and `bench/results/cold-start/2026-12-21/` are the measured cold-start baseline.
- **Experiments (not benchmarks):** Files under `bench/results/harness-test/`, `bench/results/cold-start-experiments/`, and `bench/results/spot-and-idle-experiments/` are explicitly labeled as **experiments, not benchmarks** (smoke tests, Spot placement/capacity probes, idle scale-down timing, and ECR-mirror single-variable tests).

## Repository Layout

```text
platform/
  terraform/           # Pinned VPC, EKS 1.36, 2x t3.medium system nodes, Karpenter IAM/SQS/Pod Identity
  karpenter/           # Karpenter 1.15.4 values, EC2NodeClass (al2023@v20261216), gpu-spot NodePool
  addons/              # Digest-pinned NVIDIA Kubernetes device plugin 0.20.2
  charts/vllm/         # Own digest-pinned vLLM v0.35.0 Helm chart + per-instance values
bench/
  METHOD.md            # Locked benchmark methodology
  cold-start.md        # Cold-start baseline measurements
  claims.yaml          # Claims-to-raw-file ledger
  harness/             # Slim off-GPU client, make bench / cold-start drivers, schemas, unit tests
  results/             # Immutable raw JSON outputs (baseline + labeled experiment subdirectories)
costmodel/             # Self-hosted GPU vs. API unit economics package, CLI calculator, CSV template, tests
scripts/               # Approval-gated up.sh / down.sh, zero-output leftovers.sh, validate-manifests.sh
docs/runs/             # Chronological bring-up and verification logs
```

## Quickstart (Lifecycle & Guardrails)

All cloud-provisioning commands are approval-gated and tear down to `$0/hr`:

```bash
cp .env.example .env         # set AWS_PROFILE and AWS_REGION (never commit .env)
make lint                    # offline: terraform, tflint, kubeconform, policy checks, ruff, pytest, shellcheck, gitleaks
make plan                    # read-only Terraform plan
make up                      # approval-gated EKS + Karpenter + NVIDIA plugin bring-up (0 GPU nodes at idle)
make cold-start              # reproduce cold-start baseline on g5.xlarge
make bench                   # run serving benchmark harness (see bench/METHOD.md)
make down && make leftovers  # ordered teardown (workloads -> NodePools -> 0 NodeClaims -> destroy) + zero-leftover check
```

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
