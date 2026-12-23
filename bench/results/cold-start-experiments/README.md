# EXPERIMENT (Not a Benchmark): Cold-Start Experiments

> **Label: EXPERIMENT — NOT A BENCHMARK.**
> The official cold-start **"before" baseline** is [bench/cold-start.md](../../cold-start.md) (raw files under `bench/results/cold-start/2026-12-21/`).

Files under this directory record single-variable cold-start experiments:

- **`ecr-mirror/`** (`"experiment_label": "experiment-ecr-mirror"`): 3 fresh-node `g5.xlarge` trials pulling the exact pinned `vllm/vllm-openai:v0.35.0` digest from a private `us-east-1` ECR mirror instead of Docker Hub. Measured median kubelet image pull was `308.1 s` (`308.0–308.6 s`) vs. `308.2 s` (`307.8–316.0 s`) from Docker Hub, demonstrating that pull time on `g5.xlarge` (`125 MB/s` gp3 EBS, `4` vCPUs) is local decompress/unpack-bound rather than registry-network-bound.
