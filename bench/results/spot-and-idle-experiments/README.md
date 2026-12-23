# EXPERIMENT (Not a Benchmark): Spot Probe & Idle Node Timing

> **Label: EXPERIMENT — NOT A BENCHMARK.**
> Operational experiments run on 2026-12-22 in `us-east-1` to inform [bench/METHOD.md](../../METHOD.md) and cost modeling prior to Benchmark #0.

- **`2026-12-22-spot-probe.json`** (`"experiment_label": "experiment-spot-probe"`): Region and single-AZ Spot placement scores and live Spot/On-Demand prices for `g5.xlarge`, `g6.xlarge`, `g5.2xlarge`, `g6.2xlarge`, and `g6e.xlarge`, plus a live Spot-only Karpenter launch probe (`g5.2xlarge` filled in `us-east-1c` in `8.8 s` at `$0.8356/hr`).
- **`2026-12-22-idle-node-timing.json`** (`"experiment_label": "experiment-idle-node-timing"`): Scale-down timing on `g5.xlarge` under Karpenter `consolidationPolicy: WhenEmpty` / `consolidateAfter: 60s` (`77.0 s` / `1.284 min` billable idle to EC2 `shutting-down`; `397.0 s` / `6.617 min` total to EC2 `terminated`).
