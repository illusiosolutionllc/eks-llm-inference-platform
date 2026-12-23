# Changelog

All notable changes are recorded as three dated lines per task: what changed, what was measured, and what is next.

## 2026-12-23 — Milestone 2.3: Repository published publicly on GitHub

- **Changed:** Published `illusiosolutionllc/eks-llm-inference-platform` as a public Apache-2.0 repository with locked `bench/METHOD.md`, cold-start baseline (`bench/cold-start.md`), labeled pre-Benchmark-#0 experiments, Dependabot alerts, GitHub secret scanning with push protection, and `main` branch protection requiring `Platform CI`.
- **Measured:** Initial live GitHub Actions `Platform CI` run (`Terraform, Helm, kubeconform, Python, Shell, Secrets`) passed in `30 s` on `main`; rendered README verified `0` broken relative links and `Apache-2.0` SPDX detection; AWS runtime spend remains `$0/hr`.
- **Next:** Implement the slim CPU-only benchmark client container (`python:3.12-slim` off-GPU on `system` nodes) and execute Benchmark #0 (`Qwen/Qwen2.5-1.5B-Instruct` on `g5.2xlarge` and `g6.2xlarge`) on Dec 26.

## 2026-12-23 — Pre-public release readiness: locked `METHOD.md`, `LICENSE`, `README.md`, and audit

- **Changed:** Locked `bench/METHOD.md` ahead of Benchmark #0 (`g5.2xlarge`/`g6.2xlarge` Spot-first with On-Demand fallback, unique prompts + clean vLLM engine restart between cases, slim off-GPU client on `system` nodes, pinned versions including `al2023@v20261216`, MLPerf p95 targets, headline metric, and rerun commands), added `values-g5-2xl.yaml` / `values-g6-2xl.yaml` and updated `nodepool-gpu-spot.yaml`, `result.schema.json`, `cold-start.schema.json`, `run_bench.py`, `Makefile`, and `validate-manifests.sh`; added Apache-2.0 `LICENSE`, in-progress `README.md`, `*.bundle` to `.gitignore`, and explicit experiment-only `README.md` banners in `bench/results/harness-test/`, `cold-start-experiments/`, and `spot-and-idle-experiments/`.
- **Measured:** Full-history secret/account-ID audit (`git log -p --all` grep + exact AWS account ID check) returned `0` real account IDs, ECR registry hosts, EKS endpoints, or HF tokens; `git ls-files` verified zero state/secret/bundle files tracked; `make lint` passed all Terraform, TFLint, `kubeconform`, policy invariant, `ruff`, `pytest`, `shellcheck`, and `gitleaks` checks.
- **Next:** Push to GitHub once Bijay approves, implement the slim CPU-only benchmark client container, and run Benchmark #0 (`Qwen/Qwen2.5-1.5B-Instruct` on `g5.2xlarge` and `g6.2xlarge`).

## 2026-12-22 — Harness (`make bench`) & live pre-Benchmark-#0 experiments (not benchmarks)

- **Changed:** Built `make bench` (`bench/harness/run_bench.py`) supporting `128/128`, `2048/256`, and `shared-prefix` workloads, closed-loop & open-loop modes, live AWS Spot/On-Demand prices, and `result.schema.json` validation; added `experiment_label` to result & cold-start schemas and runtime `--image-repo`/`--out-dir`/`--no-report` flags to `cold_start.py` (leaving `bench/cold-start.md` untouched).
- **Measured (experiments, not benchmarks):** Harness smoke test validated 4 schema-checked JSONs (`128/128` & `2048/256` at `c=1,4` on `g5.xlarge` under `bench/results/harness-test/`) and uncovered that `30 GiB` `t3.medium` system-node EBS cannot unpack the `~29.6 GB` `vllm/vllm-openai:v0.35.0` image (`DiskPressure` — bump to `80 GiB` before Dec 26); Spot probe scored `g5.xlarge` `2/10`, `g6.xlarge` `6/10`, `g5.2xlarge` `9/10`, `g6.2xlarge` `9/10` (`8/10` in `us-east-1b`), `g6e.xlarge` `1/10`, and filled `g5.2xlarge` Spot in `us-east-1c` in `8.8 s` at `$0.8356/hr`; idle node timing on `g5.xlarge` (`WhenEmpty` / `60s`) measured `77.0 s` (`1.284 min`) billable idle to `shutting-down` and `397.0 s` (`6.617 min`) to `terminated`; 3 fresh-node `us-east-1` ECR-mirror trials (`bench/results/cold-start-experiments/ecr-mirror/`) measured `308.1 s` (`308.0–308.6 s`) median image pull vs. `308.2 s` Docker Hub baseline, proving pull time is local CPU/gp3 EBS unpack-bound rather than registry-network-bound.
- **Next:** Tear down cluster and temporary ECR repo (`make down && make leftovers`) to `$0/hr`, bump system-node EBS size in `eks.tf` (and decide whether to include `g5.2xlarge`/`g6.2xlarge` for Spot), then prepare Milestone 2.3 / Dec 26 Benchmark #0.

## 2026-12-22 — Milestone 2.2: Parameterised vLLM chart matrix & CI workflow

- **Changed:** Added pinned GitHub Actions CI workflow (`.github/workflows/ci.yml`), explicit per-instance `resources` blocks in `values-g5xl.yaml` / `values-g6xl.yaml`, expanded `platform/charts/vllm/README.md`, 4-combo offline validation in `scripts/validate-manifests.sh`, and `make verify-chart` (`scripts/verify-vllm-matrix.sh`), recording live matrix results in `docs/runs/2026-12-22-m22-chart-matrix.md`.
- **Measured:** All 4 `(instance_type, model)` pairs installed cleanly and passed `/health`, `/v1/models`, and `/v1/chat/completions` HTTP 200: `g5.xlarge` (A10G) 1.5B (`591,872` KV tokens, `31.9 ms`) and 3B (`372,736` KV tokens, `59.1 ms`); `g6.xlarge` (L4) 1.5B (`583,680` KV tokens, `44.5 ms`) and 3B (`366,592` KV tokens, `93.4 ms`). Offline `make lint` passed 31/31 `kubeconform` checks and 17 pytest tests.
- **Next:** Run `make down && make leftovers` after Bijay's approval, then move to Milestone 2.3 (public repo prep with `LICENSE`/`README.md`, `make bench` harness, and `vllm bench serve` test deployment).

## 2026-12-21 — Milestone 2.1: Cold-start baseline (3 fresh-node + 3 warm-node on `g5.xlarge`)

- **Changed:** Added `bench/harness/cold_start.py`, `cold_start_parser.py`, `cold-start.schema.json`, `test_cold_start.py`, and `make cold-start` (leaving `platform/charts/vllm/` unchanged for baseline), recorded 6 validated raw JSON files under `bench/results/cold-start/2026-12-21/`, and generated `bench/cold-start.md`.
- **Measured:** On `g5.xlarge` (`NVIDIA A10G`, `on-demand` fallback after `g5.xlarge` Spot Placement Score `1/10`), `fresh-node` total median was `503.0s` (`500.0–512.0s` — node ready `43.0s`, `9.31 GiB` image pull `308.2s`, `2.89 GiB` weights DL→load `21.5s`, engine ready `128.0s`, probe share `2.1s`, 1st-req TTFT `65.5 ms`); `warm-node` (image cached, weights & compile cache cold) total median was `91.0s` (`91.0–91.0s` — weights DL→load `12.8s`, engine ready `89.0s`, probe share `7.1s`, 1st-req TTFT `55.0 ms`).
- **Next:** Run `make down && make leftovers` after Bijay's approval to return AWS spend to `$0/hr`, then move to Milestone 2.2–2.3 (chart verification across models/instances, public repo launch, and `make bench` harness).

## 2026-12-18 — Milestone 1.6: Own vLLM Helm chart and in-cluster chat verification

- **Changed:** Built digest-pinned `platform/charts/vllm/` (`vllm/vllm-openai:v0.35.0@sha256:626d4b15...`, `values.yaml`, `values-g5xl.yaml`, `values-g6xl.yaml`, flags `README.md`, `enableServiceLinks: false`, `progressDeadlineSeconds: 1200`, `strategy: Recreate`, `/dev/shm` memory volume, optional `HF_TOKEN` Secret), added `helm lint` + `kubeconform` + digest checks to `scripts/validate-manifests.sh`, and recorded the run in `docs/runs/2026-12-18-m16-vllm.md`.
- **Measured:** On `g5.xlarge` (NVIDIA A10G, `us-east-1c`), fresh-node pull of the 9.998 GB image took `5m 23.7s`; warm-node boot reached `/health` Ready in `95s` (`13.54s` weights download, `32.71s` engine init, `591,872` KV cache tokens / `144.50x` max concurrency at 4,096 tokens), and in-cluster `POST /v1/chat/completions` returned `HTTP 200` in `222.2 ms`. Uninstalled `vllm` immediately afterwards.
- **Next:** Run `make down && make leftovers` upon Bijay's confirmation to tear down all 87 Terraform resources to zero cost, then draft `ai-spend-checks/SPEC.md` and proceed to Milestone 2.1 (`make cold-start`).

## 2026-12-18 — Milestone 1.1–1.4 (Gate G0): Live EKS cluster, Karpenter, and first GPU pod

- **Changed:** Enabled `enable_inline_policy = true` in `platform/terraform/karpenter.tf` (resolves AWS 6,144-char managed policy limit), pinned `al2023@v20261216` in `platform/karpenter/ec2nodeclass-gpu.yaml`, enabled Bijay-approved Spot-first with On-Demand fallback (`limits.cpu: "8"`) in `platform/karpenter/nodepool-gpu-spot.yaml`, `scripts/validate-manifests.sh`, `bench/METHOD.md`, and `bench/harness/result.schema.json`, and logged Gate G0 in `docs/runs/2026-12-18-g0.md`.
- **Measured:** Attempt 1 (`spot` only across `us-east-1a/b/c`) hit 4 consecutive `InsufficientInstanceCapacity` failures (`g5.xlarge`/`g6.xlarge` Spot Placement Score `1/10`). Attempt 2 (`g6.xlarge`, `on-demand` fallback, `us-east-1c`, NVIDIA L4 24 GB, driver `580.196.11`, CUDA `13.0`) passed `nvidia-smi` in **62 s** from pod creation (`17:34:47Z` → `17:35:49Z`), with Karpenter initiating EC2 termination at `17:37:33Z` (`2m 32s` billable GPU runtime).
- **Next:** Run `make down && make leftovers` after Bijay approves the destroy plan (or proceed to Milestone 1.6 vLLM Helm chart while the cluster is warm).

## 2026-12-18 — Milestone 1.5 (Dec 18 update items 1–10): METHOD.md draft, result schema, claims ledger

- **Changed:** Authored `bench/METHOD.md` (verified against pinned `vllm` `v0.35.0` `@sha256:626d4b15...` with MLPerf p95 TTFT/TPOT bounds, `prefix_repetition` 1024+256/128 shared-prefix workload, concurrency sweep past 32 to 64/128/256, `--goodput`/`--seed`/`--ignore-eos`/`--num-warmups`, open-loop Poisson and ramp-up modes, median/min–max reporting and >10% rerun policy), `bench/harness/result.schema.json` (`schema_version: "1.0.0"` with full provenance, engine, spot start/end + on-demand price lookup, and spot events), `bench/harness/validate_result.py` + unit tests, and `bench/claims.yaml`.
- **Measured:** Offline schema unit tests (9 pytest cases), `make lint` (`terraform`, `tflint`, `kubeconform`, policy checks, `shellcheck`, `gitleaks`) — zero AWS resources touched and zero benchmark results committed yet.
- **Next:** Get Bijay's review on the diff, then run `make plan` / `make up` once the AWS CLI profile is configured and execute Gate G0 before Milestone 1.6 (vLLM Helm chart).

## 2026-12-16 — Milestone 1.1–1.3: Terraform EKS base, Karpenter, spot GPU NodePool, Make targets

- **Changed:** Added pinned Terraform base (`vpc` 6.9.0, `eks` 21.30.2, `karpenter` submodule 21.30.2, AWS provider 6.75.0, EKS 1.36, 3 AZs, single NAT gateway, 2x `t3.medium` system nodes, EKS Access Entries), Karpenter 1.15.4 Helm values, spot-only `gpu-spot` NodePool (`g5.xlarge`/`g6.xlarge`, `limits.cpu: "8"`) + `gpu` EC2NodeClass (`al2023@latest`, 100 GiB gp3, `ManagedBy=karpenter`), NVIDIA device plugin 0.20.2 digest-pinned values, approval-gated `make up`/`make down`, zero-output `make leftovers`, `make lint`, and Gate G0 `nvidia-smi` smoke test pod.
- **Measured:** Offline validation only (AWS profile pending): `terraform fmt`, `terraform validate`, `tflint`, `helm template` + `kubeconform` (against Karpenter 1.15.4 CRDs), policy invariants (spot-only, `<= 8` vCPUs, tags, digest pinning), and `gitleaks` — zero AWS resources provisioned yet.
- **Next:** Configure AWS profile, review `make plan` output, get approval for `make up`, verify `make down && make leftovers` clean, and run Gate G0 (`make gpu-smoke`) with timestamps saved to `docs/runs/2026-12-17-g0.md`.
