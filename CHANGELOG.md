# Changelog

All notable changes are recorded as three dated lines per task: what changed, what was measured, and what is next.

## 2026-12-18 — Milestone 1.5 (Dec 18 update items 1–10): METHOD.md draft, result schema, claims ledger

- **Changed:** Authored `bench/METHOD.md` (verified against pinned `vllm` `v0.35.0` `@sha256:626d4b15...` with MLPerf p95 TTFT/TPOT bounds, `prefix_repetition` 1024+256/128 shared-prefix workload, concurrency sweep past 32 to 64/128/256, `--goodput`/`--seed`/`--ignore-eos`/`--num-warmups`, open-loop Poisson and ramp-up modes, median/min–max reporting and >10% rerun policy), `bench/harness/result.schema.json` (`schema_version: "1.0.0"` with full provenance, engine, spot start/end + on-demand price lookup, and spot events), `bench/harness/validate_result.py` + unit tests, and `bench/claims.yaml`.
- **Measured:** Offline schema unit tests (9 pytest cases), `make lint` (`terraform`, `tflint`, `kubeconform`, policy checks, `shellcheck`, `gitleaks`) — zero AWS resources touched and zero benchmark results committed yet.
- **Next:** Get Bijay's review on the diff, then run `make plan` / `make up` once the AWS CLI profile is configured and execute Gate G0 before Milestone 1.6 (vLLM Helm chart).

## 2026-12-16 — Milestone 1.1–1.3: Terraform EKS base, Karpenter, spot GPU NodePool, Make targets

- **Changed:** Added pinned Terraform base (`vpc` 6.9.0, `eks` 21.30.2, `karpenter` submodule 21.30.2, AWS provider 6.75.0, EKS 1.36, 3 AZs, single NAT gateway, 2x `t3.medium` system nodes, EKS Access Entries), Karpenter 1.15.4 Helm values, spot-only `gpu-spot` NodePool (`g5.xlarge`/`g6.xlarge`, `limits.cpu: "8"`) + `gpu` EC2NodeClass (`al2023@latest`, 100 GiB gp3, `ManagedBy=karpenter`), NVIDIA device plugin 0.20.2 digest-pinned values, approval-gated `make up`/`make down`, zero-output `make leftovers`, `make lint`, and Gate G0 `nvidia-smi` smoke test pod.
- **Measured:** Offline validation only (AWS profile pending): `terraform fmt`, `terraform validate`, `tflint`, `helm template` + `kubeconform` (against Karpenter 1.15.4 CRDs), policy invariants (spot-only, `<= 8` vCPUs, tags, digest pinning), and `gitleaks` — zero AWS resources provisioned yet.
- **Next:** Configure AWS profile, review `make plan` output, get approval for `make up`, verify `make down && make leftovers` clean, and run Gate G0 (`make gpu-smoke`) with timestamps saved to `docs/runs/2026-12-17-g0.md`.
