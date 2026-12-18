# Benchmark Method (`METHOD.md`)

> **Status:** Published before Benchmark #0. No benchmark results are committed prior to making this method public.
> Every published number traces to an immutable raw JSON file under `bench/results/`, verified by `bench/results/MANIFEST.sha256` on tagged releases and indexed in `bench/claims.yaml`.

---

## 1. Objective and Headline Metrics

This benchmark measures self-hosted LLM inference price-performance on **spot-only** Amazon EKS GPU nodes managed by Karpenter, using pinned, reproducible software versions and live AWS pricing read on the day of each run.

- **Headline metric:** Cost per 1,000,000 output tokens (USD) at the **highest goodput that meets the p95 latency targets** below.
- **Secondary metrics:**
  - Self-hosted cost per request at the targets: `GPU $/hr / (requests/s at the targets * 3600 * utilisation)`.
  - Every self-hosted cost figure is reported in two lines — **GPU only** and **fully loaded** (adding EKS control plane, system nodes, NAT gateway, EBS, and data transfer) — at **100%**, **50%**, and **20%** utilisation (see `costmodel/`).
  - API break-even comparisons compare **cost per request** on the same workload against an API model of similar quality.
  - Spot reliability: interruptions, `InsufficientInstanceCapacity` NodeClaim failures, and minutes of benchmark work redone.

---

## 2. Latency Targets (SLA Bounds)

Targets adopt MLPerf's interactive/serving bounds for Llama 3.1-8B ([MLCommons](https://mlcommons.org/?p=3125)) so results are directly comparable. A setting **meets its target when both TTFT and TPOT bounds are satisfied at p95**.

| Workload | Input / Output Tokens | p95 TTFT Target | p95 TPOT Target | `--goodput` Flag (ms) |
| --- | --- | --- | --- | --- |
| `short-chat` (`random`) | 128 in / 128 out | `<= 500 ms` | `<= 30 ms` | `--goodput ttft:500 tpot:30` |
| `shared-prefix` (`prefix_repetition`) | 1,024 shared prefix + 256 unique in / 128 out | `<= 500 ms` | `<= 30 ms` | `--goodput ttft:500 tpot:30` |
| `long-context` (`random`) | 2,048 in / 256 out | `<= 2,000 ms` (2 s) | `<= 100 ms` | `--goodput ttft:2000 tpot:100` |

### Goodput definitions recorded in every run
Both complementary goodput metrics are stored in every raw JSON:
1. **p95-target goodput (SLA pass/fail at p95):** Whether `p95_ttft_ms <= target_ttft_ms` and `p95_tpot_ms <= target_tpot_ms`. Among all settings meeting both p95 bounds, the setting with the highest `output_throughput` (tok/s) and `request_throughput` (req/s) defines the peak SLA-compliant operating point.
2. **Per-request goodput (`vllm bench serve --goodput`):** `request_goodput` (req/s) computed by vLLM as `good_completed / duration_s`, counting individual requests whose per-request TTFT and TPOT both satisfy the thresholds in milliseconds.

---

## 3. Software Stack (Pinned)

All flags in this document have been verified directly against **`vllm` `v0.35.0`** source code (`vllm/benchmarks/serve.py` and `vllm/benchmarks/datasets/datasets.py`).

| Component | Pinned Version / Digest |
| --- | --- |
| vLLM server & client image | `vllm/vllm-openai:v0.35.0@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56` |
| Amazon EKS | `1.36` (AWS standard support) |
| Karpenter | `1.15.4` (`public.ecr.aws/karpenter/controller:1.15.4@sha256:b3d0fa588cfe130f92ad21eab538cf88ce77fe72a1747b515b42b1b5de0fbedf`) |
| NVIDIA k8s device plugin | `0.20.2` (`nvcr.io/nvidia/k8s-device-plugin:v0.20.2@sha256:7673383d44a84bece724d9ca8feeadf4eee69cd46475fdff614cbbca6732d463`) |
| GPU Node AMI | AL2023 NVIDIA (`al2023@latest` during bring-up; pinned `al2023@vYYYYMMDD` and exact `ami-...` ID recorded per run) |

Server and benchmark client pods **always run the exact same digest-pinned vLLM image**. The benchmark client pod runs on the non-GPU `system` node group (`workload: system`) and sends traffic over the in-cluster ClusterIP Service (`http://vllm:8000`) so load generation never competes with vLLM for GPU node resources.

---

## 4. Models and Instance Types

### Starting model
- **`Qwen/Qwen2.5-1.5B-Instruct`** (exact Hugging Face commit SHA recorded in `provenance.model_revision`).
- Additional larger models (e.g., 7B/8B class) follow the identical harness and schema once Benchmark #0 is tagged `v0`.

### Instance types (8 vCPU quota ceiling; Spot-first with On-Demand fallback)
Karpenter's `gpu-spot` NodePool prefers **EC2 Spot** (cheapest available offering first) and falls back to **On-Demand** when Spot capacity is exhausted in `us-east-1` (approved Dec 18 Gate G0 fallback, capped strictly at `limits.cpu: "8"` across both capacity types, with automatic node termination 60 s after becoming empty). Every raw JSON records the actual `capacity_type` (`"spot"` or `"on-demand"`) provisioned alongside both live Spot and On-Demand hourly prices so cost comparisons stay transparent.

| Instance Type | GPU | GPU VRAM | vCPUs | Capacity Policy |
| --- | --- | --- | --- | --- |
| `g5.xlarge` | 1x NVIDIA A10G | 24 GiB | 4 | `spot` preferred, `on-demand` fallback |
| `g6.xlarge` | 1x NVIDIA L4 | 24 GiB | 4 | `spot` preferred, `on-demand` fallback |

---

## 5. Workloads and Load Modes

### 5.1 Three workloads
All runs target `--backend openai --endpoint /v1/completions` so prompt lengths match exact requested token counts without chat-template drift.

1. **`short-chat` (`--dataset-name random`):**
   - `--random-input-len 128 --random-output-len 128 --random-range-ratio 0.0 --random-prefix-len 0`
2. **`long-context` (`--dataset-name random`):**
   - `--random-input-len 2048 --random-output-len 256 --random-range-ratio 0.0 --random-prefix-len 0`
3. **`shared-prefix` (`--dataset-name prefix_repetition`):**
   - `--prefix-repetition-prefix-len 1024 --prefix-repetition-suffix-len 256 --prefix-repetition-num-prefixes 1 --prefix-repetition-output-len 128`
   - *Verified `v0.35.0` note:* `--prefix-repetition-num-prefixes` defaults to `10` in vLLM `v0.35.0` and **must** be passed explicitly as `1` to model a single 1,024-token system prompt shared across all requests.
   - Prefix caching is enabled by default in vLLM `v0.35.0` (`enable_prefix_caching=True`); each run explicitly logs whether prefix caching is on or off (and comparison runs may toggle `--no-enable-prefix-caching` to isolate prefix-cache savings).

### 5.2 Common flags required on every run (verified against vLLM `v0.35.0`)
Every `vllm bench serve` invocation includes:
- `--goodput <targets>` (`ttft:500 tpot:30` for `short-chat` and `shared-prefix`; `ttft:2000 tpot:100` for `long-context`)
- `--seed <int>` (deterministic per trial: e.g., trial 1 = `42`, trial 2 = `43`, trial 3 = `44`)
- `--ignore-eos` (forces every request to generate the exact target output length)
- `--num-warmups <int>` (default `16`; in `v0.35.0`, warmup requests execute before the measurement timer starts and send a unique `cache_salt` per warmup request so warmups neither pollute results nor pre-prime the prefix cache)
- `--percentile-metrics ttft,tpot,itl,e2el`
- `--metric-percentiles 50,95,99`
- `--num-prompts <int>` (sized per setting so steady-state execution lasts at least 3 minutes / 180 s)
- `--save-result --result-dir <dir> --result-filename <file>`

### 5.3 Closed-loop concurrency sweep (`closed_loop`)
- `--request-rate inf` (default) with `--max-concurrency` stepped across:
  `1, 4, 16, 32, 64, 128, 256`
- Continue ascending past `32` (`64`, `128`, `256`, and further powers of 2 if needed) **until goodput falls** (a small model such as `Qwen2.5-1.5B-Instruct` typically does not saturate a 24 GiB GPU at concurrency 32).

### 5.4 Open-loop arrival-rate runs (`open_loop_poisson` and `open_loop_ramp_up`)
Fixed concurrency masks queueing tail latency under realistic traffic. Each workload is also tested open-loop using one or both of:
1. **Fixed Poisson rates (`open_loop_poisson`):**
   - `--request-rate <rps> --burstiness 1` (exponential inter-arrival times = Poisson process) across multiple request rates spanning below, near, and above the closed-loop saturation rate.
   - Omit `--max-concurrency` (so client-side semaphores do not artificially cap arrivals) and omit `--ramp-up-strategy`.
2. **Ramp-up sweep (`open_loop_ramp_up`):**
   - `--ramp-up-strategy linear` (or `exponential`), `--ramp-up-start-rps <int>`, `--ramp-up-end-rps <int>`, `--burstiness 1`.
   - *Verified `v0.35.0` constraint:* When `--ramp-up-strategy` is specified, `--request-rate` **must not** be passed (`serve.py` raises `ValueError` if `--request-rate` is set alongside `--ramp-up-strategy`).

### 5.5 Verified reference command lines (`vllm` `v0.35.0`)

Closed-loop (`short-chat`, concurrency 64, trial 1):
```bash
vllm bench serve \
  --backend openai \
  --base-url http://vllm.inference.svc.cluster.local:8000 \
  --endpoint /v1/completions \
  --model Qwen/Qwen2.5-1.5B-Instruct \
  --dataset-name random \
  --random-input-len 128 \
  --random-output-len 128 \
  --random-range-ratio 0.0 \
  --max-concurrency 64 \
  --num-prompts 2000 \
  --num-warmups 16 \
  --seed 42 \
  --ignore-eos \
  --goodput ttft:500 tpot:30 \
  --percentile-metrics ttft,tpot,itl,e2el \
  --metric-percentiles 50,95,99 \
  --save-result \
  --result-dir /tmp/bench \
  --result-filename run.json
```

Shared-prefix (`shared-prefix`, concurrency 32, trial 1):
```bash
vllm bench serve \
  --backend openai \
  --base-url http://vllm.inference.svc.cluster.local:8000 \
  --endpoint /v1/completions \
  --model Qwen/Qwen2.5-1.5B-Instruct \
  --dataset-name prefix_repetition \
  --prefix-repetition-prefix-len 1024 \
  --prefix-repetition-suffix-len 256 \
  --prefix-repetition-num-prefixes 1 \
  --prefix-repetition-output-len 128 \
  --max-concurrency 32 \
  --num-prompts 1500 \
  --num-warmups 16 \
  --seed 42 \
  --ignore-eos \
  --goodput ttft:500 tpot:30 \
  --percentile-metrics ttft,tpot,itl,e2el \
  --metric-percentiles 50,95,99 \
  --save-result \
  --result-dir /tmp/bench \
  --result-filename run.json
```

Open-loop Poisson (`long-context`, 4 req/s, trial 1):
```bash
vllm bench serve \
  --backend openai \
  --base-url http://vllm.inference.svc.cluster.local:8000 \
  --endpoint /v1/completions \
  --model Qwen/Qwen2.5-1.5B-Instruct \
  --dataset-name random \
  --random-input-len 2048 \
  --random-output-len 256 \
  --random-range-ratio 0.0 \
  --request-rate 4 \
  --burstiness 1 \
  --num-prompts 720 \
  --num-warmups 16 \
  --seed 42 \
  --ignore-eos \
  --goodput ttft:2000 tpot:100 \
  --percentile-metrics ttft,tpot,itl,e2el \
  --metric-percentiles 50,95,99 \
  --save-result \
  --result-dir /tmp/bench \
  --result-filename run.json
```

---

## 6. Trials, Aggregation, and Rerun Policy

- **Trials:** Every `(instance_type, model, workload, load_setting)` runs **3 independent trials**.
- **Reporting:** Each setting is reported as the **median** and **min–max** across its 3 trials. **Never average p95 values across trials.**
- **Variance / rerun rule:** If the 3 trials for a setting spread by more than **10%** — defined as `(max - min) / median > 0.10` on `output_throughput_tok_s`, `request_goodput_rps`, `p95_ttft_ms`, or `p95_tpot_ms` — the setting is rerun (3 fresh trials).
- **No dropped data:** Superseded, failed, and spot-interrupted runs remain committed under `bench/results/` with `outcome` (`failed` / `interrupted`) or `rerun_of` / `superseded_by` metadata. Nothing is silently removed or edited by hand.

---

## 7. Data Collected Per Raw JSON (`bench/harness/result.schema.json`)

Every raw JSON validates against `bench/harness/result.schema.json` (`schema_version: "1.0.0"`) and records:

1. **Provenance:** `schema_version`, `run_id`, `outcome` (`ok` | `failed` | `interrupted`), `started_at_utc`, `ended_at_utc`, `region`, `availability_zone`, `instance_type`, `capacity_type` (`"spot"`), `ami_id`, `kubernetes_version`, `karpenter_version`, `gpu_name`, `gpu_driver_version`, `image_digest`, `chart_version`, `model_id`, `model_revision`, `repo_commit_sha`, `command_line`.
2. **Engine configuration:** `vllm_server_version`, `vllm_client_version`, `max_num_seqs`, `max_num_batched_tokens`, `gpu_memory_utilization`, `max_model_len`, `dtype`, `enable_prefix_caching`, `kv_cache_size_tokens`, `kv_cache_max_concurrency`, and the verbatim `kv_cache_startup_log_line` logged by vLLM at startup (`GPU KV cache size: <N> tokens, Maximum concurrency for <L> tokens per request: <X>x`).
3. **Workload & load config:** workload name, dataset name & token lengths, load mode (`closed_loop` | `open_loop_poisson` | `open_loop_ramp_up`), concurrency / request-rate / burstiness / ramp-up parameters, `num_prompts`, `num_warmups`, `seed`, `ignore_eos`, `trial_index`, `trial_count`, `goodput_targets_ms`.
4. **Benchmark metrics & SLA evaluation:** All summary metrics emitted by `vllm bench serve --save-result` (`duration_s`, `completed`, `failed`, `total_input_tokens`, `total_output_tokens`, `request_throughput_rps`, `request_goodput_rps`, `output_throughput_tok_s`, `total_token_throughput_tok_s`, `max_output_tokens_per_s`, `max_concurrent_requests`, plus `mean`, `median`, `std`, `p50`, `p95`, `p99` in ms for `ttft`, `tpot`, `itl`, `e2el`) and `sla_evaluation` (`meets_p95_ttft`, `meets_p95_tpot`, `meets_all_p95_targets`).
5. **Prices (read live on the day — never hard-coded):**
   - `spot_price_start_usd_hr` and `spot_price_end_usd_hr` from `aws ec2 describe-spot-price-history` for the exact `(region, availability_zone, instance_type)` at run start and end.
   - `on_demand_price_usd_hr` for the same `(region, instance_type)` from the AWS Price List API (`aws pricing get-products`, lookup only).
6. **Spot events:** `interruptions`, `insufficient_capacity_failures` (NodeClaim launches that failed for lack of spot capacity), `minutes_of_work_redone`, and optional event notes.

---

## 8. Integrity, Claims Ledger, and Reproducibility

- **Raw immutability & checksums:** Every tagged release generates `bench/results/MANIFEST.sha256` covering all committed raw JSON files:
  ```bash
  find bench/results -type f -name '*.json' | LC_ALL=C sort | xargs shasum -a 256 > bench/results/MANIFEST.sha256
  shasum -a 256 -c bench/results/MANIFEST.sha256
  ```
- **Claims registry (`bench/claims.yaml`):** Every number published on the website, README, or a blog post has an entry in `bench/claims.yaml` recording its `claim`, `proof_label`, `run_id`, and `raw_file` (plus `scenario` for cold-start claims).
- **How to rerun:**
  1. Provision the cluster: `make up` (requires explicit plan approval; launches 0 GPU nodes until a workload schedules).
  2. Run the benchmark suite: `make bench MODEL=Qwen/Qwen2.5-1.5B-Instruct INSTANCES=g5.xlarge,g6.xlarge`.
  3. Validate raw JSON outputs against `bench/harness/result.schema.json`.
  4. Tear down completely and verify zero billable resources remain: `make down && make leftovers` (`make leftovers` must print nothing and exit 0).
