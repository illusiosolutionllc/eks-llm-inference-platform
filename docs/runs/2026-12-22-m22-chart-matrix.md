# Milestone 2.2 Run Log — vLLM Chart Matrix Verification (2026-12-22)

Verified `platform/charts/vllm` (`v0.1.0`, `vllm/vllm-openai:v0.35.0@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56`) installs cleanly across two models (`Qwen/Qwen2.5-1.5B-Instruct` and `Qwen/Qwen2.5-3B-Instruct`) and both instance-type values files (`values-g5xl.yaml` and `values-g6xl.yaml`).

| Instance Type | Values File | Model | Capacity & AZ | GPU & Driver | KV Cache Capacity | `/health` | `/v1/chat/completions` | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `g5.xlarge` | `values-g5xl.yaml` | `Qwen/Qwen2.5-1.5B-Instruct` | `on-demand` / `us-east-1c` | NVIDIA A10G, 580.196.11 | 591,872 tokens, Maximum concurrency for 4,096 tokens per request: 144.50x | HTTP 200 | HTTP 200 (0.031909s) | PASS |
| `g5.xlarge` | `values-g5xl.yaml` | `Qwen/Qwen2.5-3B-Instruct` | `on-demand` / `us-east-1c` | NVIDIA A10G, 580.196.11 | 372,736 tokens, Maximum concurrency for 4,096 tokens per request: 91.00x | HTTP 200 | HTTP 200 (0.059086s) | PASS |
| `g6.xlarge` | `values-g6xl.yaml` | `Qwen/Qwen2.5-1.5B-Instruct` | `on-demand` / `us-east-1c` | NVIDIA L4, 580.196.11 | 583,680 tokens, Maximum concurrency for 4,096 tokens per request: 142.50x | HTTP 200 | HTTP 200 (0.044522s) | PASS |
| `g6.xlarge` | `values-g6xl.yaml` | `Qwen/Qwen2.5-3B-Instruct` | `on-demand` / `us-east-1c` | NVIDIA L4, 580.196.11 | 366,592 tokens, Maximum concurrency for 4,096 tokens per request: 89.50x | HTTP 200 | HTTP 200 (0.093441s) | PASS |
