# vLLM Helm Chart (`platform/charts/vllm`)

Digest-pinned Helm chart deploying `vllm/vllm-openai:v0.35.0` as an in-cluster OpenAI-compatible inference service on EKS GPU nodes managed by Karpenter.

## Engine Flags Reference (`vllm` `v0.35.0`)

| Flag | vLLM Default | Chosen Value | Reason |
| --- | --- | --- | --- |
| `--model` | *(required)* | `Qwen/Qwen2.5-1.5B-Instruct` | Starting benchmark model (fits easily in 24 GiB VRAM with ample KV cache) |
| `--dtype` | `auto` | `bfloat16` | Native Tensor Core support on both NVIDIA A10G (`g5.xlarge`, sm_86) and L4 (`g6.xlarge`, sm_89); avoids fp16 overflow |
| `--max-model-len` | model max (32,768) | `4096` | Covers longest `METHOD.md` workload (`2048 in + 256 out = 2304`) with headroom while preserving KV cache concurrency |
| `--gpu-memory-utilization` | `0.9` | `0.9` | Allocates 90% of 24 GiB VRAM for weights + KV cache while leaving headroom for CUDA runtime/graphs |
| `--max-num-seqs` | engine default (`1024` / `256`) | `256` | Explicitly caps active decode sequences to match the top of the `METHOD.md` concurrency sweep (`1..256`) |
| `--max-num-batched-tokens` | engine default | `8192` | Explicit chunked-prefill token budget per iteration, logged in every raw benchmark JSON |
| `--enable-prefix-caching` | `true` (`v0.35.0`) | `true` | Enables automatic prefix caching for the `shared-prefix` (`prefix_repetition`) workload; toggleable via `engine.enablePrefixCaching: false` |
| `--host` / `--port` | `""` / `8000` | `0.0.0.0` / `8000` | Binds ClusterIP Service port `8000` inside the pod |

## Install Examples

```bash
# Default values (schedules on g5.xlarge or g6.xlarge via NodePool/gpu-spot)
helm upgrade --install vllm platform/charts/vllm \
  --namespace inference --create-namespace \
  --wait --timeout 10m

# Pin specifically to g6.xlarge (NVIDIA L4)
helm upgrade --install vllm platform/charts/vllm \
  --namespace inference --create-namespace \
  -f platform/charts/vllm/values-g6xl.yaml \
  --wait --timeout 10m
```
