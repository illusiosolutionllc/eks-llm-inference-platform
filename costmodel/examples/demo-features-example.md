# Unit Economics Summary (DEMO)

Every self-hosted figure is shown on two lines — **GPU only** and **Fully loaded** (GPU + EKS control plane + system nodes + NAT gateway + EBS + data transfer) — at **100%**, **50%**, and **20%** utilisation, using SLA-compliant goodput.

| Feature | Line | GPU / API | Cost/Req @100% | Cost/Req @50% | Cost/Req @20% | $/1M Out @100% | $/1M Out @50% | $/1M Out @20% | Margin @100% / @50% / @20% | API Break-Even Util |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `support-reply` (DEMO) | Self-hosted (GPU only) | `g5.2xlarge` (spot, $0.8356/hr) | $0.000019 | $0.000039 | $0.000097 | $0.151 | $0.302 | $0.756 | 96.1% / 92.3% / 80.7% | 8.8% |
| `support-reply` (DEMO) | Self-hosted (Fully loaded) | `g5.2xlarge` + overhead ($1.0888/hr) | $0.000025 | $0.000050 | $0.000126 | $0.197 | $0.394 | $0.985 | 95.0% / 89.9% / 74.8% | 11.4% |
| `support-reply` (DEMO) | Comparable API | `comparable-small-api-demo` ($0.15/$0.60 per 1M) | $0.000221 | $0.000221 | $0.000221 | $1.725 | $1.725 | $1.725 | 55.8% | baseline |
| `summarise` (DEMO) | Self-hosted (GPU only) | `g5.2xlarge` (spot, $0.8356/hr) | $0.000052 | $0.000103 | $0.000258 | $0.201 | $0.403 | $1.007 | 93.6% / 87.1% / 67.8% | 11.2% |
| `summarise` (DEMO) | Self-hosted (Fully loaded) | `g5.2xlarge` + overhead ($1.0888/hr) | $0.000067 | $0.000134 | $0.000336 | $0.263 | $0.525 | $1.313 | 91.6% / 83.2% / 58.0% | 14.6% |
| `summarise` (DEMO) | Comparable API | `comparable-small-api-demo` ($0.15/$0.60 per 1M) | $0.000461 | $0.000461 | $0.000461 | $1.800 | $1.800 | $1.800 | 42.4% | baseline |
| `classify` (DEMO) | Self-hosted (GPU only) | `g5.2xlarge` (spot, $0.8356/hr) | $0.000009 | $0.000019 | $0.000046 | $0.580 | $1.161 | $2.901 | 69.1% / 38.1% / -54.7% | 19.3% |
| `classify` (DEMO) | Self-hosted (Fully loaded) | `g5.2xlarge` + overhead ($1.0888/hr) | $0.000012 | $0.000024 | $0.000060 | $0.756 | $1.512 | $3.781 | 59.7% / 19.3% / -101.6% | 25.2% |
| `classify` (DEMO) | Comparable API | `comparable-small-api-demo` ($0.15/$0.60 per 1M) | $0.000048 | $0.000048 | $0.000048 | $3.000 | $3.000 | $3.000 | -60.0% | baseline |
