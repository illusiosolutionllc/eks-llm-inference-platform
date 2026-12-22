# vLLM Helm Chart (`platform/charts/vllm`)

Digest-pinned Helm chart deploying `vllm/vllm-openai:v0.35.0` as an in-cluster OpenAI-compatible inference service on EKS GPU nodes managed by Karpenter.

## Engine Flags Reference (`vllm` `v0.35.0`)

| Flag | vLLM Default | Chosen Value | Reason |
| --- | --- | --- | --- |
| `--model` | *(required)* | `Qwen/Qwen2.5-1.5B-Instruct` | Starting benchmark model (fits easily in 24 GiB VRAM with ample KV cache; overridable via `--set model.id=...`; note `v0.35.0` also accepts positional model tag) |
| `--dtype` | `auto` | `bfloat16` | Native Tensor Core support on both NVIDIA A10G (`g5.xlarge`, sm_86) and L4 (`g6.xlarge`, sm_89); avoids fp16 overflow |
| `--max-model-len` | model max (32,768) | `4096` | Covers longest `METHOD.md` workload (`2048 in + 256 out = 2304`) with headroom while preserving KV cache concurrency |
| `--gpu-memory-utilization` | `0.9` | `0.9` | Allocates 90% of 24 GiB VRAM for weights + KV cache while leaving headroom for CUDA runtime/graphs |
| `--max-num-seqs` | engine default (`1024` / `256`) | `256` | Explicitly caps active decode sequences to match the top of the `METHOD.md` concurrency sweep (`1..256`) |
| `--max-num-batched-tokens` | engine default | `8192` | Explicit chunked-prefill token budget per iteration, logged in every raw benchmark JSON |
| `--enable-prefix-caching` | `true` (`v0.35.0`) | `true` | Enables automatic prefix caching for the `shared-prefix` (`prefix_repetition`) workload; toggleable via `engine.enablePrefixCaching: false` |
| `--host` / `--port` | `""` / `8000` | `0.0.0.0` / `8000` | Binds ClusterIP Service port `8000` inside the pod |

## Kubernetes Deployment Settings

| Setting | Default | Chosen Value | Reason |
| --- | --- | --- | --- |
| `spec.template.spec.enableServiceLinks` | `true` | `false` | Prevents Kubernetes from injecting `VLLM_PORT=tcp://...` (from Service `vllm`), which crashes vLLM `v0.35.0`'s env var parser |
| `spec.progressDeadlineSeconds` | `600` | `1200` | Accommodates fresh-node ~9.31 GiB image pull (~5m) + weights download + cold `torch.compile` without failing Deployment progress |
| `spec.strategy.type` | `RollingUpdate` | `Recreate` | Prevents surge pods from requesting a second GPU node inside the 8-vCPU quota on Helm upgrades |
| `/dev/shm` (`emptyDir.medium`) | disk (`64Mi` default) | `Memory`, `2Gi` | Prevents PyTorch / NCCL shared-memory exhaustion on 16 GiB RAM GPU nodes |
| `resources` (`values-g5xl.yaml` / `values-g6xl.yaml`) | unbounded | req `2` CPU / `8Gi` / `1` GPU; lim `3500m` / `12Gi` / `1` GPU | Sized to observed EKS AL2023 allocatable (~`3920m` CPU, ~`14162Mi` RAM) with DaemonSet headroom |
| `hfTokenSecret` | none | `hf-token` (`optional: true`) | Injects `HF_TOKEN` / `HUGGING_FACE_HUB_TOKEN` when present without blocking public models |

## Instance Values Files

- `values-g5xl.yaml`: targets `g5.xlarge` (`1x NVIDIA A10G`, 24 GiB VRAM, 4 vCPUs, 16 GiB RAM)
- `values-g6xl.yaml`: targets `g6.xlarge` (`1x NVIDIA L4`, 24 GiB VRAM, 4 vCPUs, 16 GiB RAM)

## Install Examples

```bash
# Default model on g5.xlarge (NVIDIA A10G)
helm upgrade --install vllm platform/charts/vllm \
  --namespace inference --create-namespace \
  -f platform/charts/vllm/values-g5xl.yaml \
  --wait --timeout 15m

# Second model on g6.xlarge (NVIDIA L4)
helm upgrade --install vllm platform/charts/vllm \
  --namespace inference --create-namespace \
  -f platform/charts/vllm/values-g6xl.yaml \
  --set model.id=Qwen/Qwen2.5-3B-Instruct \
  --wait --timeout 15m
```
