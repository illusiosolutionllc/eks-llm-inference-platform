# EXPERIMENT (Not a Benchmark): Harness Smoke Test

> **Label: EXPERIMENT — NOT A BENCHMARK.**
> Do not cite these numbers as official serving benchmarks or cost-per-token figures.

These 4 raw JSON files validate `make bench` (`bench/harness/run_bench.py`) end-to-end against `bench/harness/result.schema.json` on `g5.xlarge` (`Qwen/Qwen2.5-1.5B-Instruct`, `8` prompts / `2` warmups, `1` trial, `c=1` and `c=4`, co-located client fallback after `30 GiB` `t3.medium` system-node disk exhaustion).

Every JSON file carries `"experiment_label": "experiment-harness-smoke-test-colocated-client"`. Official serving benchmarks follow [bench/METHOD.md](../../METHOD.md) (`g5.2xlarge` and `g6.2xlarge` Spot-first, slim off-GPU client on `system` nodes, engine restart between cases, 3 trials per setting).
