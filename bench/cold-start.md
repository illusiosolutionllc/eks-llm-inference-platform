# Cold-Start Baseline (`bench/cold-start.md`)

> **Baseline note:** The **`fresh-node`** runs below are the measured **"before" baseline** for the website's 8-minute cold-start figure (zero GPU nodes → Karpenter node launch → ~10 GB image pull → Hugging Face weights download → cold `torch.compile` → `/health` Ready). Every cold-start figure must name its scenario (`fresh-node`, `warm-node`, or `warm-node-s3-mountpoint`).

## Test Configuration
- **Instance type:** `g5.xlarge` (NVIDIA A10G, region `us-east-1`, AMI `ami-06cbd68e90158f1e7`)
- **vLLM image:** `vllm/vllm-openai:v0.35.0@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56` — size `9.31 GiB (9,998,305,618 bytes)`
- **Model:** `Qwen/Qwen2.5-1.5B-Instruct` (revision `989aa7980e4cf806f80c7fef2b1adb7bc71aa306`) — size `2.89 GiB (3,098,973,447 bytes)`
- **Chart:** `platform/charts/vllm` `0.1.0` (unchanged baseline; compile cache = `cold`, weights cache = `cold`)
- **Probes:** startup `{'path': '/health', 'port': 'http', 'initialDelaySeconds': 15, 'periodSeconds': 10, 'timeoutSeconds': 5, 'failureThreshold': 60, 'successThreshold': 1}`, readiness `{'path': '/health', 'port': 'http', 'initialDelaySeconds': 0, 'periodSeconds': 10, 'timeoutSeconds': 5, 'failureThreshold': 3, 'successThreshold': 1}`, liveness `{'path': '/health', 'port': 'http', 'initialDelaySeconds': 0, 'periodSeconds': 30, 'timeoutSeconds': 5, 'failureThreshold': 3, 'successThreshold': 1}`
- **Raw JSON files:** `bench/results/cold-start/2026-12-21/`

## Per-Run Breakdown (UTC API & Log Timestamps)

Columns show the four main parts (**Node Ready**, **Image Pull**, **Weights DL→Loaded**, **Engine Ready**), the gaps (**Pod→NodeClaim**, **Node Ready→Scheduled**, **Container Created→Started**, **Startup Complete→Pod Ready** probe share), **Total** (`Pod Created → Pod Ready`), and **First-Request TTFT** (streaming `/v1/chat/completions` right after `/health` Ready). *Note: Weights DL→Loaded and Startup Complete→Pod Ready occur inside Engine Ready (`Container Started → Pod Ready`).*

| Scenario & Run | Outcome | Cap | Pod→NC | Node Ready | Node→Sched | Image Pull (kubelet) | Ctn Create→Start | Weights DL→Load | Engine Ready | Startup→Ready (Probe) | **Total (Pod→Ready)** | **1st Req TTFT** | Raw File |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `fresh-node` #1 | ok | on-demand | 12.0s | 43.0s | 7.0s | 308.2s | 5.0s | 21.5s | 127.0s | 0.0s | **503.0s** | **69.0 ms** | `20261221T164650Z-g5xl-fresh-node-r1.json` |
| `fresh-node` #2 | ok | on-demand | 11.0s | 43.0s | 8.0s | 316.0s | 5.0s | 22.8s | 128.0s | 2.1s | **512.0s** | **63.7 ms** | `20261221T170228Z-g5xl-fresh-node-r2.json` |
| `fresh-node` #3 | ok | on-demand | 11.0s | 39.0s | 9.0s | 307.8s | 4.0s | 20.6s | 128.0s | 4.1s | **500.0s** | **65.5 ms** | `20261221T171757Z-g5xl-fresh-node-r3.json` |
| `warm-node` #1 | ok | on-demand | — | — | — | 0.0s | 1.0s | 15.9s | 89.0s | 2.7s | **91.0s** | **56.0 ms** | `20261221T172652Z-g5xl-warm-node-r1.json` |
| `warm-node` #2 | ok | on-demand | — | — | — | 0.0s | 1.0s | 12.8s | 89.0s | 7.1s | **91.0s** | **54.2 ms** | `20261221T172853Z-g5xl-warm-node-r2.json` |
| `warm-node` #3 | ok | on-demand | — | — | — | 0.0s | 0.0s | 12.5s | 90.0s | 8.9s | **91.0s** | **55.0 ms** | `20261221T173054Z-g5xl-warm-node-r3.json` |

## Scenario Summary — Median (Min–Max)

| Scenario | Valid Runs | Node Ready | Image Pull | Weights DL→Load | Engine Ready | Probe Share | **Total (Pod→Ready)** | **1st Req TTFT** |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fresh-node` | 3 | 43.0s (39.0–43.0s) | 308.2s (307.8–316.0s) | 21.5s (20.6–22.8s) | 128.0s (127.0–128.0s) | 2.1s (0.0–4.1s) | **503.0s (500.0–512.0s)** | **65.5 ms (63.7–69.0 ms)** |
| `warm-node` | 3 | — | 0.0s (0.0–0.0s) | 12.8s (12.5–15.9s) | 89.0s (89.0–90.0s) | 7.1s (2.7–8.9s) | **91.0s (91.0–91.0s)** | **55.0 ms (54.2–56.0 ms)** |
