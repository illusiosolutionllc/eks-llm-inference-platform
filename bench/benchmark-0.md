# Benchmark #0 Report (`bench/benchmark-0.md`)

> Raw immutable JSON files: `bench/results/2026-12-29/` (checksummed in `bench/results/MANIFEST.sha256`).
> Every setting is reported as **median (min–max)** across its 3 trials — never an average of p95s.
> Cost inputs use **goodput at the p95 latency targets** (never raw throughput).
> Fixed non-GPU cluster overhead (`$0.2532/hr`: EKS control plane `$0.1000` + 2x `t3.medium` system nodes `$0.0832` + NAT gateway `$0.0450` + EBS `$0.0150` + transfer `$0.0100`) is **charged in full to one GPU** (single-GPU cluster baseline; multi-GPU deployments amortize this fixed cost across `N` GPUs).
> Closed-loop and open-loop Poisson results are reported in **separate tables** (never mixed in one 'best' row). Each instance is evaluated at **both its recorded day-of-run Spot price and On-Demand price**, with `Actual Cap` noting which purchase type ran on AWS.

## 1A. Closed-Loop Headline Cost at Highest SLA-Compliant Goodput (`closed_loop`)

| Instance | Workload | Best SLA Setting | Actual Cap | Price Basis | Hourly | Goodput Out Tok/s | Goodput rps | Line | $/1M Out @100% / @50% / @20% | Cost/Req @100% / @50% / @20% |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | --- | ---: | ---: |
| `g5.2xlarge` | `long-context` | `c=32` | on-demand | Spot | $0.8549/hr | 1204.9 | 4.71 | GPU only | $0.197 / $0.394 / $0.985 | $0.000050 / $0.000101 / $0.000252 |
| `g5.2xlarge` | `long-context` | `c=32` | on-demand | Spot | $1.1081/hr | 1204.9 | 4.71 | Fully loaded (1 GPU) | $0.255 / $0.511 / $1.277 | $0.000065 / $0.000131 / $0.000327 |
| `g5.2xlarge` | `long-context` | `c=32` | on-demand | On-Demand | $1.2120/hr | 1204.9 | 4.71 | GPU only | $0.279 / $0.559 / $1.397 | $0.000072 / $0.000143 / $0.000358 |
| `g5.2xlarge` | `long-context` | `c=32` | on-demand | On-Demand | $1.4652/hr | 1204.9 | 4.71 | Fully loaded (1 GPU) | $0.338 / $0.676 / $1.689 | $0.000086 / $0.000173 / $0.000432 |
| `g5.2xlarge` | `shared-prefix` | `c=32` | on-demand | Spot | $0.8549/hr | 2198.8 | 17.18 | GPU only | $0.108 / $0.216 / $0.540 | $0.000014 / $0.000028 / $0.000069 |
| `g5.2xlarge` | `shared-prefix` | `c=32` | on-demand | Spot | $1.1081/hr | 2198.8 | 17.18 | Fully loaded (1 GPU) | $0.140 / $0.280 / $0.700 | $0.000018 / $0.000036 / $0.000090 |
| `g5.2xlarge` | `shared-prefix` | `c=32` | on-demand | On-Demand | $1.2120/hr | 2198.8 | 17.18 | GPU only | $0.153 / $0.306 / $0.766 | $0.000020 / $0.000039 / $0.000098 |
| `g5.2xlarge` | `shared-prefix` | `c=32` | on-demand | On-Demand | $1.4652/hr | 2198.8 | 17.18 | Fully loaded (1 GPU) | $0.185 / $0.370 / $0.926 | $0.000024 / $0.000047 / $0.000118 |
| `g5.2xlarge` | `short-chat` | `c=64` | on-demand | Spot | $0.8549/hr | 4693.7 | 36.67 | GPU only | $0.051 / $0.101 / $0.253 | $0.000006 / $0.000013 / $0.000032 |
| `g5.2xlarge` | `short-chat` | `c=64` | on-demand | Spot | $1.1081/hr | 4693.7 | 36.67 | Fully loaded (1 GPU) | $0.066 / $0.131 / $0.328 | $0.000008 / $0.000017 / $0.000042 |
| `g5.2xlarge` | `short-chat` | `c=64` | on-demand | On-Demand | $1.2120/hr | 4693.7 | 36.67 | GPU only | $0.072 / $0.143 / $0.359 | $0.000009 / $0.000018 / $0.000046 |
| `g5.2xlarge` | `short-chat` | `c=64` | on-demand | On-Demand | $1.4652/hr | 4693.7 | 36.67 | Fully loaded (1 GPU) | $0.087 / $0.173 / $0.434 | $0.000011 / $0.000022 / $0.000055 |
| `g6.2xlarge` | `long-context` | `c=32` | spot | Spot | $0.7240/hr | 783.5 | 3.06 | GPU only | $0.257 / $0.513 / $1.283 | $0.000066 / $0.000131 / $0.000329 |
| `g6.2xlarge` | `long-context` | `c=32` | spot | Spot | $0.9772/hr | 783.5 | 3.06 | Fully loaded (1 GPU) | $0.346 / $0.693 / $1.732 | $0.000089 / $0.000177 / $0.000443 |
| `g6.2xlarge` | `long-context` | `c=32` | spot | On-Demand | $0.9776/hr | 783.5 | 3.06 | GPU only | $0.347 / $0.693 / $1.733 | $0.000089 / $0.000177 / $0.000444 |
| `g6.2xlarge` | `long-context` | `c=32` | spot | On-Demand | $1.2308/hr | 783.5 | 3.06 | Fully loaded (1 GPU) | $0.436 / $0.873 / $2.182 | $0.000112 / $0.000223 / $0.000559 |
| `g6.2xlarge` | `shared-prefix` | `c=16` | spot | Spot | $0.7240/hr | 934.9 | 7.30 | GPU only | $0.215 / $0.430 / $1.076 | $0.000028 / $0.000055 / $0.000138 |
| `g6.2xlarge` | `shared-prefix` | `c=16` | spot | Spot | $0.9772/hr | 934.9 | 7.30 | Fully loaded (1 GPU) | $0.290 / $0.581 / $1.452 | $0.000037 / $0.000074 / $0.000186 |
| `g6.2xlarge` | `shared-prefix` | `c=16` | spot | On-Demand | $0.9776/hr | 934.9 | 7.30 | GPU only | $0.290 / $0.581 / $1.452 | $0.000037 / $0.000074 / $0.000186 |
| `g6.2xlarge` | `shared-prefix` | `c=16` | spot | On-Demand | $1.2308/hr | 934.9 | 7.30 | Fully loaded (1 GPU) | $0.366 / $0.731 / $1.828 | $0.000047 / $0.000094 / $0.000234 |
| `g6.2xlarge` | `short-chat` | `c=64` | spot | Spot | $0.7240/hr | 2925.2 | 22.85 | GPU only | $0.069 / $0.138 / $0.344 | $0.000009 / $0.000018 / $0.000044 |
| `g6.2xlarge` | `short-chat` | `c=64` | spot | Spot | $0.9772/hr | 2925.2 | 22.85 | Fully loaded (1 GPU) | $0.093 / $0.186 / $0.464 | $0.000012 / $0.000024 / $0.000059 |
| `g6.2xlarge` | `short-chat` | `c=64` | spot | On-Demand | $0.9776/hr | 2925.2 | 22.85 | GPU only | $0.093 / $0.186 / $0.464 | $0.000012 / $0.000024 / $0.000059 |
| `g6.2xlarge` | `short-chat` | `c=64` | spot | On-Demand | $1.2308/hr | 2925.2 | 22.85 | Fully loaded (1 GPU) | $0.117 / $0.234 / $0.584 | $0.000015 / $0.000030 / $0.000075 |

## 1B. Open-Loop Poisson Headline Cost at Highest SLA-Compliant Goodput (`open_loop_poisson`, `burstiness=1.0`)

| Instance | Workload | Best SLA Setting | Actual Cap | Price Basis | Hourly | Goodput Out Tok/s | Goodput rps | Line | $/1M Out @100% / @50% / @20% | Cost/Req @100% / @50% / @20% |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | --- | ---: | ---: |
| `g5.2xlarge` | `long-context` | `rate=5.0rps` | on-demand | Spot | $0.8549/hr | 1165.9 | 4.55 | GPU only | $0.204 / $0.407 / $1.018 | $0.000052 / $0.000104 / $0.000261 |
| `g5.2xlarge` | `long-context` | `rate=5.0rps` | on-demand | Spot | $1.1081/hr | 1165.9 | 4.55 | Fully loaded (1 GPU) | $0.264 / $0.528 / $1.320 | $0.000068 / $0.000135 / $0.000338 |
| `g5.2xlarge` | `long-context` | `rate=5.0rps` | on-demand | On-Demand | $1.2120/hr | 1165.9 | 4.55 | GPU only | $0.289 / $0.578 / $1.444 | $0.000074 / $0.000148 / $0.000370 |
| `g5.2xlarge` | `long-context` | `rate=5.0rps` | on-demand | On-Demand | $1.4652/hr | 1165.9 | 4.55 | Fully loaded (1 GPU) | $0.349 / $0.698 / $1.745 | $0.000089 / $0.000179 / $0.000447 |
| `g5.2xlarge` | `shared-prefix` | `rate=14.0rps` | on-demand | Spot | $0.8549/hr | 1776.2 | 13.88 | GPU only | $0.134 / $0.267 / $0.668 | $0.000017 / $0.000034 / $0.000086 |
| `g5.2xlarge` | `shared-prefix` | `rate=14.0rps` | on-demand | Spot | $1.1081/hr | 1776.2 | 13.88 | Fully loaded (1 GPU) | $0.173 / $0.347 / $0.866 | $0.000022 / $0.000044 / $0.000111 |
| `g5.2xlarge` | `shared-prefix` | `rate=14.0rps` | on-demand | On-Demand | $1.2120/hr | 1776.2 | 13.88 | GPU only | $0.190 / $0.379 / $0.948 | $0.000024 / $0.000049 / $0.000121 |
| `g5.2xlarge` | `shared-prefix` | `rate=14.0rps` | on-demand | On-Demand | $1.4652/hr | 1776.2 | 13.88 | Fully loaded (1 GPU) | $0.229 / $0.458 / $1.146 | $0.000029 / $0.000059 / $0.000147 |
| `g5.2xlarge` | `short-chat` | `rate=32.0rps` | on-demand | Spot | $0.8549/hr | 3883.2 | 30.34 | GPU only | $0.061 / $0.122 / $0.306 | $0.000008 / $0.000016 / $0.000039 |
| `g5.2xlarge` | `short-chat` | `rate=32.0rps` | on-demand | Spot | $1.1081/hr | 3883.2 | 30.34 | Fully loaded (1 GPU) | $0.079 / $0.159 / $0.396 | $0.000010 / $0.000020 / $0.000051 |
| `g5.2xlarge` | `short-chat` | `rate=32.0rps` | on-demand | On-Demand | $1.2120/hr | 3883.2 | 30.34 | GPU only | $0.087 / $0.173 / $0.433 | $0.000011 / $0.000022 / $0.000055 |
| `g5.2xlarge` | `short-chat` | `rate=32.0rps` | on-demand | On-Demand | $1.4652/hr | 3883.2 | 30.34 | Fully loaded (1 GPU) | $0.105 / $0.210 / $0.524 | $0.000013 / $0.000027 / $0.000067 |
| `g6.2xlarge` | `long-context` | `rate=2.0rps` | spot | Spot | $0.7240/hr | 469.4 | 1.83 | GPU only | $0.428 / $0.857 / $2.142 | $0.000110 / $0.000219 / $0.000548 |
| `g6.2xlarge` | `long-context` | `rate=2.0rps` | spot | Spot | $0.9772/hr | 469.4 | 1.83 | Fully loaded (1 GPU) | $0.578 / $1.157 / $2.892 | $0.000148 / $0.000296 / $0.000740 |
| `g6.2xlarge` | `long-context` | `rate=2.0rps` | spot | On-Demand | $0.9776/hr | 469.4 | 1.83 | GPU only | $0.579 / $1.157 / $2.893 | $0.000148 / $0.000296 / $0.000741 |
| `g6.2xlarge` | `long-context` | `rate=2.0rps` | spot | On-Demand | $1.2308/hr | 469.4 | 1.83 | Fully loaded (1 GPU) | $0.728 / $1.457 / $3.642 | $0.000186 / $0.000373 / $0.000932 |
| `g6.2xlarge` | `shared-prefix` | `rate=13.0rps` | spot | Spot | $0.7240/hr | 1550.6 | 12.11 | GPU only | $0.130 / $0.259 / $0.648 | $0.000017 / $0.000033 / $0.000083 |
| `g6.2xlarge` | `shared-prefix` | `rate=13.0rps` | spot | Spot | $0.9772/hr | 1550.6 | 12.11 | Fully loaded (1 GPU) | $0.175 / $0.350 / $0.875 | $0.000022 / $0.000045 / $0.000112 |
| `g6.2xlarge` | `shared-prefix` | `rate=13.0rps` | spot | On-Demand | $0.9776/hr | 1550.6 | 12.11 | GPU only | $0.175 / $0.350 / $0.876 | $0.000022 / $0.000045 / $0.000112 |
| `g6.2xlarge` | `shared-prefix` | `rate=13.0rps` | spot | On-Demand | $1.2308/hr | 1550.6 | 12.11 | Fully loaded (1 GPU) | $0.220 / $0.441 / $1.102 | $0.000028 / $0.000056 / $0.000141 |
| `g6.2xlarge` | `short-chat` | `rate=28.0rps` | spot | Spot | $0.7240/hr | 3348.4 | 26.16 | GPU only | $0.060 / $0.120 / $0.300 | $0.000008 / $0.000015 / $0.000038 |
| `g6.2xlarge` | `short-chat` | `rate=28.0rps` | spot | Spot | $0.9772/hr | 3348.4 | 26.16 | Fully loaded (1 GPU) | $0.081 / $0.162 / $0.405 | $0.000010 / $0.000021 / $0.000052 |
| `g6.2xlarge` | `short-chat` | `rate=28.0rps` | spot | On-Demand | $0.9776/hr | 3348.4 | 26.16 | GPU only | $0.081 / $0.162 / $0.405 | $0.000010 / $0.000021 / $0.000052 |
| `g6.2xlarge` | `short-chat` | `rate=28.0rps` | spot | On-Demand | $1.2308/hr | 3348.4 | 26.16 | Fully loaded (1 GPU) | $0.102 / $0.204 / $0.511 | $0.000013 / $0.000026 / $0.000065 |

## 2. Full Sweep Results — Median (Min–Max)

| Instance | Workload | Mode / Setting | Trials (ok/fail) | Cap | Out Tok/s | Goodput (rps) | p95 TTFT (ms) | p95 TPOT (ms) | SLA Met | Rerun (>10%)? | Spot (Int / ICE) |
| --- | --- | --- | :---: | --- | ---: | ---: | ---: | ---: | :---: | :---: | :---: |
| `g5.2xlarge` | `long-context` | `closed_loop` `c=1` | 3/0 | on-demand | 118.5 (118.5–118.5) | 0.46 (0.46–0.46) | 123.6 (122.4–125.0) | 8.00 (8.00–8.00) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `long-context` | `closed_loop` `c=4` | 3/0 | on-demand | 389.2 (388.9–389.2) | 1.52 (1.52–1.52) | 427.1 (425.3–430.4) | 9.84 (9.84–9.85) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `long-context` | `closed_loop` `c=16` | 3/0 | on-demand | 950.9 (948.3–951.0) | 3.71 (3.70–3.71) | 1333.4 (1333.2–1435.6) | 16.25 (15.90–16.26) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `long-context` | `closed_loop` `c=32` | 3/0 | on-demand | 1227.6 (1225.0–1230.3) | 4.71 (4.70–4.72) | 1552.1 (1459.3–1554.4) | 24.46 (24.36–24.46) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `long-context` | `closed_loop` `c=64` | 3/0 | on-demand | 1443.3 (1441.7–1444.4) | 5.32 (5.32–5.33) | 2533.2 (2525.2–2538.5) | 42.01 (41.56–42.02) | No | No | 0 / 0 |
| `g5.2xlarge` | `long-context` | `open_loop_poisson` `rate=3.0rps` | 3/0 | on-demand | 689.9 (671.5–742.8) | 2.69 (2.62–2.90) | 258.2 (251.9–354.6) | 18.40 (17.70–19.31) | Yes | **YES** | 0 / 0 |
| `g5.2xlarge` | `long-context` | `open_loop_poisson` `rate=5.0rps` | 3/0 | on-demand | 1165.9 (1136.0–1197.6) | 4.55 (4.44–4.68) | 591.4 (492.2–644.2) | 55.33 (38.45–70.22) | Yes | **YES** | 0 / 0 |
| `g5.2xlarge` | `shared-prefix` | `closed_loop` `c=1` | 3/0 | on-demand | 122.8 (122.8–122.8) | 0.96 (0.96–0.96) | 30.8 (29.4–30.9) | 7.98 (7.98–7.98) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `shared-prefix` | `closed_loop` `c=4` | 3/0 | on-demand | 443.9 (442.6–444.6) | 3.47 (3.46–3.47) | 89.5 (87.6–89.6) | 8.82 (8.82–8.82) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `shared-prefix` | `closed_loop` `c=16` | 3/0 | on-demand | 1418.4 (1413.6–1418.7) | 11.08 (11.04–11.08) | 248.1 (243.3–248.1) | 10.91 (10.90–11.01) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `shared-prefix` | `closed_loop` `c=32` | 3/0 | on-demand | 2221.9 (2191.2–2226.8) | 17.18 (16.92–17.31) | 448.6 (410.0–450.4) | 13.83 (13.55–14.12) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `shared-prefix` | `closed_loop` `c=64` | 3/0 | on-demand | 3184.2 (3159.2–3203.1) | 5.74 (4.42–11.30) | 761.0 (750.3–818.9) | 18.72 (18.64–19.01) | No | **YES** | 0 / 0 |
| `g5.2xlarge` | `shared-prefix` | `open_loop_poisson` `rate=14.0rps` | 3/0 | on-demand | 1776.2 (1669.7–1848.0) | 13.88 (13.04–14.44) | 104.0 (99.4–107.3) | 17.67 (16.26–18.11) | Yes | **YES** | 0 / 0 |
| `g5.2xlarge` | `shared-prefix` | `open_loop_poisson` `rate=22.0rps` | 3/0 | on-demand | 2453.0 (2414.6–2491.8) | 1.64 (0.27–2.73) | 3827.9 (3018.7–7873.9) | 105.41 (104.65–108.90) | No | **YES** | 0 / 0 |
| `g5.2xlarge` | `short-chat` | `closed_loop` `c=1` | 3/0 | spot | 124.4 (124.3–124.4) | 0.97 (0.97–0.97) | 20.9 (20.7–21.2) | 7.95 (7.95–7.95) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `short-chat` | `closed_loop` `c=4` | 3/0 | on-demand | 471.8 (470.0–472.3) | 3.69 (3.67–3.69) | 50.2 (49.6–51.2) | 8.34 (8.34–8.34) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `short-chat` | `closed_loop` `c=16` | 3/0 | on-demand | 1681.8 (1679.3–1684.0) | 13.14 (13.12–13.16) | 135.3 (132.2–137.5) | 9.26 (9.24–9.27) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `short-chat` | `closed_loop` `c=32` | 3/0 | on-demand | 2870.8 (2870.2–2871.2) | 22.43 (22.42–22.43) | 219.4 (215.6–231.0) | 10.79 (10.78–10.83) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `short-chat` | `closed_loop` `c=64` | 3/0 | on-demand | 4693.7 (4688.2–4712.1) | 36.67 (36.63–36.73) | 417.5 (382.4–423.9) | 12.88 (12.73–12.94) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `short-chat` | `closed_loop` `c=128` | 3/0 | on-demand | 6425.7 (6421.2–6524.3) | 22.77 (21.47–27.54) | 773.4 (739.5–800.0) | 18.55 (18.11–18.85) | No | **YES** | 0 / 0 |
| `g5.2xlarge` | `short-chat` | `open_loop_poisson` `rate=20.0rps` | 3/0 | on-demand | 2470.3 (2395.4–2637.9) | 19.30 (18.71–20.61) | 56.1 (54.8–56.4) | 10.95 (10.69–11.25) | Yes | No | 0 / 0 |
| `g5.2xlarge` | `short-chat` | `open_loop_poisson` `rate=32.0rps` | 3/0 | on-demand | 3883.2 (3765.1–4046.4) | 30.34 (29.41–31.61) | 75.8 (72.8–81.0) | 15.74 (14.54–17.40) | Yes | **YES** | 0 / 0 |
| `g5.2xlarge` | `short-chat` | `open_loop_poisson` `rate=42.0rps` | 3/0 | on-demand | 4966.5 (4892.1–5119.2) | 25.81 (11.60–33.70) | 145.1 (131.9–472.8) | 38.31 (37.05–47.59) | No | **YES** | 0 / 0 |
| `g6.2xlarge` | `long-context` | `closed_loop` `c=1` | 3/0 | spot | 71.0 (70.9–71.0) | 0.28 (0.28–0.28) | 138.4 (136.8–139.1) | 13.64 (13.63–13.64) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `long-context` | `closed_loop` `c=4` | 3/0 | spot | 241.2 (241.0–241.6) | 0.94 (0.94–0.94) | 544.3 (542.9–544.8) | 16.09 (16.08–16.09) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `long-context` | `closed_loop` `c=16` | 3/0 | spot | 619.9 (619.1–622.0) | 2.40 (2.40–2.41) | 1466.3 (1395.0–1570.2) | 24.97 (24.24–25.17) | Yes | **YES** | 0 / 0 |
| `g6.2xlarge` | `long-context` | `closed_loop` `c=32` | 3/0 | spot | 816.6 (816.0–819.3) | 3.06 (3.05–3.09) | 1858.8 (1785.8–1862.0) | 37.20 (37.20–37.26) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `long-context` | `closed_loop` `c=64` | 3/0 | spot | 919.0 (914.6–920.4) | 2.87 (2.86–2.88) | 3169.7 (3086.9–3265.5) | 66.08 (66.05–66.45) | No | No | 0 / 0 |
| `g6.2xlarge` | `long-context` | `open_loop_poisson` `rate=2.0rps` | 3/0 | spot | 469.4 (456.7–535.4) | 1.83 (1.78–2.09) | 290.0 (280.1–328.5) | 26.08 (24.81–26.57) | Yes | **YES** | 0 / 0 |
| `g6.2xlarge` | `long-context` | `open_loop_poisson` `rate=4.0rps` | 3/0 | spot | 852.0 (839.3–864.4) | 2.80 (1.10–3.28) | 1164.8 (597.8–1332.1) | 112.99 (68.60–179.73) | No | **YES** | 0 / 0 |
| `g6.2xlarge` | `shared-prefix` | `closed_loop` `c=1` | 3/0 | spot | 73.6 (73.4–73.8) | 0.57 (0.57–0.58) | 31.5 (31.4–33.2) | 13.49 (13.45–13.50) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `shared-prefix` | `closed_loop` `c=4` | 3/0 | spot | 275.1 (274.0–275.7) | 2.15 (2.14–2.15) | 95.0 (88.3–96.9) | 14.30 (14.25–14.35) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `shared-prefix` | `closed_loop` `c=16` | 3/0 | spot | 934.9 (933.6–942.1) | 7.30 (7.29–7.36) | 272.2 (260.9–279.3) | 16.75 (16.61–16.78) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `shared-prefix` | `closed_loop` `c=32` | 3/0 | spot | 1503.9 (1502.3–1510.4) | 9.56 (9.02–11.26) | 510.7 (492.5–518.7) | 20.70 (20.13–20.73) | No | **YES** | 0 / 0 |
| `g6.2xlarge` | `shared-prefix` | `closed_loop` `c=64` | 3/0 | spot | 2140.3 (2140.0–2157.0) | 3.85 (3.57–4.72) | 872.1 (842.0–1010.3) | 27.73 (27.64–28.51) | No | **YES** | 0 / 0 |
| `g6.2xlarge` | `shared-prefix` | `open_loop_poisson` `rate=7.0rps` | 3/0 | spot | 876.4 (822.0–898.4) | 6.85 (6.42–7.02) | 84.7 (83.2–89.2) | 18.96 (18.46–19.24) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `shared-prefix` | `open_loop_poisson` `rate=13.0rps` | 3/0 | spot | 1634.1 (1550.6–1710.6) | 12.11 (11.65–12.70) | 145.9 (128.8–147.6) | 29.16 (26.18–30.49) | Yes | **YES** | 0 / 0 |
| `g6.2xlarge` | `short-chat` | `closed_loop` `c=1` | 3/0 | spot | 74.4 (74.2–74.8) | 0.58 (0.58–0.58) | 27.6 (27.3–30.3) | 13.36 (13.32–13.41) | Yes | **YES** | 0 / 0 |
| `g6.2xlarge` | `short-chat` | `closed_loop` `c=4` | 3/0 | spot | 287.6 (285.9–287.7) | 2.25 (2.23–2.25) | 55.2 (55.0–56.6) | 13.70 (13.70–13.79) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `short-chat` | `closed_loop` `c=16` | 3/0 | spot | 1046.6 (1044.6–1053.2) | 8.18 (8.16–8.23) | 148.3 (136.0–149.3) | 15.00 (14.89–15.03) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `short-chat` | `closed_loop` `c=32` | 3/0 | spot | 1806.7 (1796.9–1814.4) | 14.11 (14.04–14.18) | 254.2 (250.1–254.6) | 17.28 (17.22–17.37) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `short-chat` | `closed_loop` `c=64` | 3/0 | spot | 2964.2 (2947.8–2983.2) | 22.85 (22.80–23.13) | 464.6 (439.3–476.0) | 20.77 (20.73–20.83) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `short-chat` | `closed_loop` `c=128` | 3/0 | spot | 4280.5 (4250.5–4297.0) | 14.15 (13.98–15.95) | 880.9 (874.4–896.0) | 28.14 (28.08–28.26) | No | **YES** | 0 / 0 |
| `g6.2xlarge` | `short-chat` | `open_loop_poisson` `rate=12.0rps` | 3/0 | spot | 1511.9 (1438.4–1582.3) | 11.81 (11.24–12.36) | 63.2 (62.8–64.7) | 16.80 (16.57–16.98) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `short-chat` | `open_loop_poisson` `rate=20.0rps` | 3/0 | spot | 2431.2 (2358.6–2590.3) | 18.99 (18.43–20.24) | 78.3 (77.0–81.2) | 19.43 (18.84–20.15) | Yes | No | 0 / 0 |
| `g6.2xlarge` | `short-chat` | `open_loop_poisson` `rate=28.0rps` | 3/0 | spot | 3348.4 (3268.8–3461.9) | 26.16 (25.54–27.05) | 100.2 (98.9–107.3) | 25.58 (24.17–27.41) | Yes | **YES** | 0 / 0 |

## 3. Spot Events & Superseded / Interrupted Audit Log

- **Total raw JSON files recorded:** 148 (active in tables above: 138, superseded: 10)
- **Spot interruptions:** 1
- **Spot insufficient-capacity / quota launch failures:** 1
- **Minutes of benchmark work redone:** 8.30 min

| Run ID | Instance | Cap | Outcome | Superseded By | Spot Int / ICE / Redone (min) | Notes |
| --- | --- | --- | --- | --- | :---: | --- |
| `20261229T061339Z-g52xl-short-chat-c4-t1` | `g5.2xlarge` | spot | `ok` | `20261229T093457Z-g52xl-short-chat-c4-t1` | 0 / 0 / 0.00 | Superseded by clean 3-trial rerun |
| `20261229T061505Z-g52xl-short-chat-c4-t2` | `g5.2xlarge` | spot | `ok` | `20261229T093625Z-g52xl-short-chat-c4-t2` | 0 / 0 / 0.00 | Superseded by clean 3-trial rerun |
| `20261229T061631Z-g52xl-short-chat-c4-t3` | `g5.2xlarge` | spot | `ok` | `20261229T093753Z-g52xl-short-chat-c4-t3` | 0 / 0 / 0.00 | Superseded by clean 3-trial rerun |
| `20261229T061945Z-g52xl-short-chat-c16-t1` | `g5.2xlarge` | spot | `ok` | `20261229T073129Z-g52xl-short-chat-c16-t1` | 0 / 0 / 0.00 | Superseded by clean 3-trial rerun |
| `20261229T062114Z-g52xl-short-chat-c16-t2` | `g5.2xlarge` | spot | `ok` | `20261229T073303Z-g52xl-short-chat-c16-t2` | 0 / 0 / 0.00 | Superseded by clean 3-trial rerun |
| `20261229T062240Z-g52xl-short-chat-c16-t3` | `g5.2xlarge` | spot | `interrupted` | `20261229T073436Z-g52xl-short-chat-c16-t3` | 1 / 1 / 8.30 | AWS Spot interruption notice (spot_interrupted) received by Karpenter on NodeClaim gpu-spot-4974c (ip-10-0-2-232.ec2.internal, us-east-1a) at 2026-12-29T06:23:10Z mid-trial (429/912 requests failed during 7-8 min failover). Replacement Spot NodeClaim gpu-spot-l9qqd hit MaxSpotInstanceCountExceeded while interrupted instance drained; Karpenter automatically fell back to on-demand g5.2xlarge NodeClaim gpu-spot-bgq5q in us-east-1b. |
| `20261229T074452Z-g52xl-short-chat-c64-t1` | `g5.2xlarge` | on-demand | `ok` | `20261229T094108Z-g52xl-short-chat-c64-t1` | 0 / 0 / 0.00 | Superseded by clean 3-trial rerun |
| `20261229T074607Z-g52xl-short-chat-c64-t2` | `g5.2xlarge` | on-demand | `ok` | `20261229T094217Z-g52xl-short-chat-c64-t2` | 0 / 0 / 0.00 | Superseded by clean 3-trial rerun |
| `20261229T074722Z-g52xl-short-chat-c64-t3` | `g5.2xlarge` | on-demand | `ok` | `20261229T094332Z-g52xl-short-chat-c64-t3` | 0 / 0 / 0.00 | Superseded by clean 3-trial rerun |
| `20261229T084736Z-g52xl-long-context-c16-t1` | `g5.2xlarge` | on-demand | `ok` | `20261229T090221Z-g52xl-long-context-c16-t1` | 0 / 0 / 0.00 | Superseded by clean 3-trial rerun |

## 4. Key Engineering Findings & Methodology Notes

- **Test configuration (`v0`, `2026-12-29`, `us-east-1`):** `Qwen/Qwen2.5-1.5B-Instruct` (`989aa7980e4cf806f80c7fef2b1adb7bc71aa306`) on `vllm/vllm-openai:v0.35.0@sha256:626d4b15...` (`bfloat16`, `max_model_len=4096`, `gpu_memory_utilization=0.9`, `max_num_seqs=256`, `max_num_batched_tokens=8192`, prefix caching enabled), AL2023 GPU AMI `ami-06cbd68e90158f1e7` (`al2023@v20261216`), slim off-GPU client (`python:3.12-slim@sha256:d34834...`) on `t3.medium` system nodes, clean vLLM engine restart between every `(workload, load_setting)` case, `16` excluded warmups with unique `cache_salt`, and `TARGET_DURATION_S=60` (60 s steady-state per trial across 3 trials, seeds `42`/`43`/`44`).
- **Single-GPU overhead attribution:** In Tables 1A and 1B, `Fully loaded (1 GPU)` charges the entire `$0.2532/hr` fixed non-GPU cluster overhead (EKS control plane `$0.1000` + 2× `t3.medium` system nodes `$0.0832` + NAT gateway `$0.0450` + EBS `$0.0150` + transfer `$0.0100`) to **one GPU**. In a multi-GPU cluster (`N` GPUs), this fixed overhead divides across `N` GPUs and fully loaded cost converges toward the GPU-only line.
- **Live AWS Spot reliability & automatic failover:**
  - `g5.2xlarge` (1× NVIDIA A10G, 24 GiB) initially filled on **Spot** in `us-east-1a` (`$0.8266/hr`, NodeClaim `gpu-spot-4974c`). After `23.5 min`, AWS issued a Spot interruption notice (`06:23:10Z`) during `short-chat` `c=16` trial 3 (`429/912` requests failed, `8.30 min` redone). Karpenter's SQS interruption controller immediately cordoned/drained the node; its replacement Spot NodeClaim (`gpu-spot-l9qqd`) hit `MaxSpotInstanceCountExceeded` because the dying 8-vCPU Spot instance still held the Spot quota during its 2-minute notice window, and Karpenter automatically failed over to **On-Demand** `g5.2xlarge` (`gpu-spot-bgq5q`, `us-east-1b`, `$1.2120/hr`; live `us-east-1b` Spot reference price `$0.8549/hr`) in `11 s` (`06:23:23Z`).
  - `g6.2xlarge` (1× NVIDIA L4, 24 GiB) filled on **Spot** in `us-east-1b` (`$0.7240/hr`; On-Demand reference price `$0.9776/hr`, NodeClaim `gpu-spot-5hbjs`) and ran `3h 37m` continuously across all 23 settings (69 trials) with **0 interruptions** and **0 capacity failures**.
- **Apples-to-apples GPU comparison (both Spot and On-Demand, modes separated):**
  - **Closed-loop (Table 1A):** On an equal purchase-type basis — **Spot vs. Spot** (`$0.8549` vs. `$0.7240/hr`) AND **On-Demand vs. On-Demand** (`$1.2120` vs. `$0.9776/hr`) — `g5.2xlarge` (A10G, 600 GB/s HBM) outperforms `g6.2xlarge` (L4, 300 GB/s) on every workload, both GPU-only and fully loaded (1 GPU). On `short-chat c=64`, `g5.2xlarge` reaches `$0.051` Spot / `$0.072` On-Demand GPU-only (`$0.066` / `$0.087` fully loaded 1 GPU at 100%) vs. `g6.2xlarge` `$0.069` Spot / `$0.093` On-Demand GPU-only (`$0.093` / `$0.117` fully loaded 1 GPU).
  - **Open-loop Poisson (Table 1B):** Staggered Poisson arrivals (`burstiness=1.0`) eliminate closed-loop synchronized batch-prefill spikes, keeping `p95 TTFT` low (`75.8–145.9 ms`) until decode saturation trips `p95 TPOT` (`> 30 ms`) or causes queueing collapse (`g5.2xlarge` `shared-prefix` `22 rps` jumped to `3,828 ms` p95 TTFT / `105 ms` TPOT). At the tested open-loop rates (`32` vs. `28 rps` on `short-chat`, `14` vs. `13 rps` on `shared-prefix`), `g5.2xlarge` and `g6.2xlarge` are nearly tied on Spot vs. Spot (`$0.061` vs. `$0.060` GPU-only; `$0.079` vs. `$0.081` fully loaded 1 GPU on `short-chat`), while `g5.2xlarge` leads by `>2×` on `long-context` (`$0.204` vs. `$0.428` Spot GPU-only). Comparing actual paid capacity (`g5.2xlarge` On-Demand after failover vs. `g6.2xlarge` Spot) quantifies the real-world `+42%` GPU cost penalty of falling back from Spot to On-Demand.
- **Illustrative API break-even (1.5B model vs. illustrative API pricing):** In [`costmodel/examples/benchmark-0-report.md`](../costmodel/examples/benchmark-0-report.md), these measured `Qwen/Qwen2.5-1.5B-Instruct` (**1.5B small model**) operating points are evaluated against an **illustrative small-model API reference price** (`$0.15/1M` input, `$0.60/1M` output; `80%` cached input at `$0.075/1M` on `shared-prefix`), with the `$0.2532/hr` cluster overhead charged to 1 GPU. Under those illustrative API prices, closed-loop 1-GPU fully loaded break-even utilisation is `8.7%–11.6%` (`g5.2xlarge` Spot/OD) and `12.4%–15.6%` (`g6.2xlarge` Spot/OD) on `short-chat`, `9.3%–12.3%` (`g5.2xlarge`) / `19.4%–24.4%` (`g6.2xlarge`) on `shared-prefix`, and `14.2%–18.8%` (`g5.2xlarge`) / `19.3%–24.2%` (`g6.2xlarge`) on `long-context`. Substitute your actual target model quality tier and live API rate in `costmodel calc` before making build-vs-buy decisions.
- **Trial spread transparency:** All six **closed-loop** headline operating points (`g5.2xlarge` `short-chat c=64`, `shared-prefix c=32`, `long-context c=32`; `g6.2xlarge` `short-chat c=64`, `shared-prefix c=16`, `long-context c=32`) pass `<= 10%` spread across 3 trials. Open-loop 60-second Poisson runs across distinct random seeds (`42`, `43`, `44`) show expected Poisson arrival sampling variance (`1/sqrt(N)` ≈ `6–15%`).

