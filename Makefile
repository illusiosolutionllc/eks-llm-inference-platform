SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help

TF_DIR := platform/terraform
AWS_REGION ?= us-east-1
CLUSTER_NAME ?= eks-llm-inference

.PHONY: help plan up down leftovers kubeconfig lint gpu-smoke cold-start verify-chart bench gateway-up monitoring-up demo-saas

help: ## Show available targets
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z0-9_-]+:.*##/ {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

plan: ## Initialize Terraform and print execution plan (read-only)
	terraform -chdir=$(TF_DIR) init -input=false
	terraform -chdir=$(TF_DIR) plan -input=false -var="aws_region=$(AWS_REGION)"

up: ## Create EKS cluster, Karpenter, spot GPU NodePool, and NVIDIA device plugin (approval-gated)
	@./scripts/up.sh

down: ## Ordered teardown: workloads -> NodePools -> wait NodeClaims=0 -> terraform destroy -> leftovers
	@./scripts/down.sh

leftovers: ## List any billable AWS resources with Project=eks-llm-inference-platform (prints nothing when clean)
	@./scripts/leftovers.sh

kubeconfig: ## Refresh local kubeconfig for the EKS cluster
	@CLUSTER=$$(terraform -chdir=$(TF_DIR) output -raw cluster_name 2>/dev/null || echo $(CLUSTER_NAME)); \
	REGION=$$(terraform -chdir=$(TF_DIR) output -raw aws_region 2>/dev/null || echo $(AWS_REGION)); \
	aws eks update-kubeconfig --region "$$REGION" --name "$$CLUSTER"

lint: ## Run Terraform fmt/validate/tflint, kubeconform + policy checks, and gitleaks secret scan
	@echo "==> Terraform fmt & validate"
	terraform fmt -check -recursive $(TF_DIR)
	terraform -chdir=$(TF_DIR) init -backend=false -input=false >/dev/null
	terraform -chdir=$(TF_DIR) validate
	@echo "==> TFLint"
	tflint --chdir=$(TF_DIR) --init
	tflint --chdir=$(TF_DIR)
	@echo "==> Kubernetes & Karpenter manifest validation"
	./scripts/validate-manifests.sh
	@echo "==> Benchmark schema, slim client, costmodel & demo-saas tests + Python lint"
	uv run --no-project --with jsonschema --with rfc3339-validator --with pytest --with pyyaml --with ruff \
		bash -c 'ruff check bench/harness costmodel demo-saas scripts/gateway-keys.py && pytest -q bench/harness/ && python -c "import yaml; yaml.safe_load(open(\"bench/claims.yaml\"))"'
	uv run --project costmodel --with pytest pytest -q costmodel/tests
	uv run --project demo-saas --with pytest pytest -q demo-saas/tests
	@echo "==> Shell script lint (shellcheck)"
	shellcheck scripts/*.sh
	@echo "==> Secret scan (gitleaks)"
	gitleaks dir . --config .gitleaks.toml --redact --no-banner
	gitleaks git . --config .gitleaks.toml --redact --no-banner

gpu-smoke: ## Gate G0: run one-shot nvidia-smi pod on a spot GPU node (prompts before creating GPU node)
	@echo "This will schedule pod/gpu-smoke-test requesting 1 spot GPU (g5.xlarge or g6.xlarge)."
	@read -r -p "Launch Gate G0 spot GPU smoke test pod? [y/N] " confirm; \
	if [[ ! "$$confirm" =~ ^[Yy]$$ ]]; then echo "Aborted."; exit 1; fi; \
	kubectl delete pod gpu-smoke-test -n default --ignore-not-found >/dev/null 2>&1 || true; \
	echo "pod_created=$$(date -u +%Y-%m-%dT%H:%M:%SZ)"; \
	kubectl apply -f scripts/g0-gpu-smoke-test.yaml; \
	echo "Watching NodeClaim & pod startup (timeout 10m)..."; \
	kubectl wait --for=jsonpath='{.status.phase}'=Succeeded pod/gpu-smoke-test -n default --timeout=10m; \
	echo "pod_succeeded=$$(date -u +%Y-%m-%dT%H:%M:%SZ)"; \
	kubectl logs pod/gpu-smoke-test -n default; \
	kubectl delete pod gpu-smoke-test -n default --ignore-not-found

cold-start: ## Run Milestone 2.1 cold-start baseline (3 fresh-node + 3 warm-node runs on g5.xlarge)
	@echo "=== Resources used by make cold-start ==="
	@echo "- Deployment/vllm + Service/vllm in namespace 'inference' (pinned g5.xlarge, values-g5xl.yaml)"
	@echo "- 3 fresh-node runs (each on a brand-new g5.xlarge; waits for full node termination between runs)"
	@echo "- 3 warm-node runs (keeps fresh #3 node via karpenter.sh/do-not-disrupt=true; image cached, weights & compile cache cold)"
	@echo "- Streaming /v1/chat/completions client pod on system nodes right after /health Ready"
	@echo "- Raw JSON output -> bench/results/cold-start/$(or $(COLD_START_DATE),$(shell date -u +%Y-%m-%d))/"
	@echo "- Summary table  -> bench/cold-start.md"
	@echo "========================================="
	@set -a; [ -f .env ] && source .env; set +a; \
	uv run --no-project --with jsonschema --with rfc3339-validator \
		python bench/harness/cold_start.py \
		--date "$(or $(COLD_START_DATE),$(shell date -u +%Y-%m-%d))" \
		--region "$${AWS_REGION:-$(AWS_REGION)}" \
		--instance-type "$${INSTANCE_TYPE:-g5.xlarge}" \
		--fresh-runs "$${FRESH_RUNS:-3}" \
		--warm-runs "$${WARM_RUNS:-3}" \
		--spot-timeout-minutes "$${SPOT_TIMEOUT_MINUTES:-20}"

verify-chart: ## Milestone 2.2: verify vLLM Helm chart installs with 2 models on g5.xlarge and g6.xlarge
	@echo "=== Resources used by make verify-chart ==="
	@echo "- Installs platform/charts/vllm with Qwen/Qwen2.5-1.5B-Instruct and Qwen/Qwen2.5-3B-Instruct"
	@echo "- Runs on 1x g5.xlarge (values-g5xl.yaml, reused for both models) then 1x g6.xlarge (values-g6xl.yaml, reused)"
	@echo "- Uninstalls vllm and removes do-not-disrupt annotations automatically on exit"
	@echo "- Writes run log -> docs/runs/$(shell date -u +%Y-%m-%d)-m22-chart-matrix.md"
	@echo "==========================================="
	@./scripts/verify-vllm-matrix.sh

bench: ## Run vLLM serving benchmark harness (workloads 128/128, 2k/256, shared-prefix; raw JSON per run)
	@echo "=== Resources used by make bench ==="
	@echo "- Deploys platform/charts/vllm in namespace 'inference' per instance in INSTANCES=$(or $(INSTANCES),g5.2xlarge,g6.2xlarge)"
	@echo "- Runs serving benchmark (model=$(or $(MODEL),Qwen/Qwen2.5-1.5B-Instruct), workloads=$(or $(WORKLOADS),short-chat,long-context), mode=$(or $(LOAD_MODE),closed_loop), concurrencies=$(or $(CONCURRENCIES),1,4,16,32), trials=$(or $(TRIALS),3))"
	@echo "- Slim client runs off the GPU node on system nodes (workload=system); engine restarts between cases"
	@echo "- Schema-validated raw JSONs -> $(or $(OUT_DIR),bench/results/$(shell date -u +%Y-%m-%d))/"
	@echo "===================================="
	@set -a; [ -f .env ] && source .env; set +a; \
	uv run --no-project --with jsonschema --with rfc3339-validator \
		python bench/harness/run_bench.py \
		--model "$(or $(MODEL),Qwen/Qwen2.5-1.5B-Instruct)" \
		--instances "$(or $(INSTANCES),g5.2xlarge,g6.2xlarge)" \
		--workloads "$(or $(WORKLOADS),short-chat,long-context)" \
		--load-mode "$(or $(LOAD_MODE),closed_loop)" \
		--concurrencies "$(or $(CONCURRENCIES),1,4,16,32)" \
		$(if $(REQUEST_RATES),--request-rates "$(REQUEST_RATES)",) \
		--trials "$(or $(TRIALS),3)" \
		--num-prompts "$(or $(NUM_PROMPTS),200)" \
		$(if $(TARGET_DURATION_S),--target-duration-s "$(TARGET_DURATION_S)",) \
		$(if $(STOP_WHEN_GOODPUT_FALLS),--stop-when-goodput-falls,) \
		--num-warmups "$(or $(NUM_WARMUPS),16)" \
		--region "$${AWS_REGION:-$(AWS_REGION)}" \
		$(if $(OUT_DIR),--out-dir "$(OUT_DIR)",) \
		$(if $(EXPERIMENT_LABEL),--experiment-label "$(EXPERIMENT_LABEL)",) \
		$(if $(CLIENT_PLACEMENT),--client-placement "$(CLIENT_PLACEMENT)",) \
		$(if $(CLIENT_IMAGE),--client-image "$(CLIENT_IMAGE)",) \
		$(if $(IMAGE_REPO),--image-repo "$(IMAGE_REPO)",) \
		$(if $(FORCE_RESTART_FIRST),--force-restart-first,) \
		$(if $(UNINSTALL_AFTER),--uninstall-after,)

gateway-up: ## Milestone 3.1: deploy digest-pinned LiteLLM gateway + Postgres (gp3 PVC) and provision feature keys
	@./scripts/gateway-up.sh

monitoring-up: ## Milestone 3.3: deploy kube-prometheus-stack, DCGM profiling exporter, ServiceMonitors, and Grafana dashboard
	@./scripts/monitoring-up.sh

demo-saas: ## Milestone 3.2: run synthetic DEMO SaaS traffic generator through LiteLLM gateway
	@echo "=== Running synthetic DEMO SaaS workload (mode=$(or $(MODE),normal), requests=$(or $(REQUESTS),30)) ==="
	@uv run --project demo-saas demo-saas \
		--mode "$(or $(MODE),normal)" \
		--requests "$(or $(REQUESTS),30)" \
		--concurrency "$(or $(CONCURRENCY),4)" \
		$(if $(BASE_URL),--base-url "$(BASE_URL)",) \
		$(if $(DURATION_S),--duration-s "$(DURATION_S)",) \
		$(if $(OUT_JSONL),--out-jsonl "$(OUT_JSONL)",)
