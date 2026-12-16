# Changelog

All notable changes are recorded as three dated lines per task: what changed, what was measured, and what is next.

## 2026-12-16 — Milestone 1.1–1.3: Terraform EKS base, Karpenter, spot GPU NodePool, Make targets

- **Changed:** Added pinned Terraform base (`vpc` 6.9.0, `eks` 21.30.2, `karpenter` submodule 21.30.2, AWS provider 6.75.0, EKS 1.36, 3 AZs, single NAT gateway, 2x `t3.medium` system nodes, EKS Access Entries), Karpenter 1.15.4 Helm values, spot-only `gpu-spot` NodePool (`g5.xlarge`/`g6.xlarge`, `limits.cpu: "8"`) + `gpu` EC2NodeClass (`al2023@latest`, 100 GiB gp3, `ManagedBy=karpenter`), NVIDIA device plugin 0.20.2 digest-pinned values, approval-gated `make up`/`make down`, zero-output `make leftovers`, `make lint`, and Gate G0 `nvidia-smi` smoke test pod.
- **Measured:** Offline validation only (AWS profile pending): `terraform fmt`, `terraform validate`, `tflint`, `helm template` + `kubeconform` (against Karpenter 1.15.4 CRDs), policy invariants (spot-only, `<= 8` vCPUs, tags, digest pinning), and `gitleaks` — zero AWS resources provisioned yet.
- **Next:** Configure AWS profile, review `make plan` output, get approval for `make up`, verify `make down && make leftovers` clean, and run Gate G0 (`make gpu-smoke`) with timestamps saved to `docs/runs/2026-12-17-g0.md`.
