#!/usr/bin/env bash
set -euo pipefail

# Deploys the digest-pinned LiteLLM gateway + Postgres StatefulSet (10 GiB gp3 PVC)
# into namespace 'gateway', provisions one virtual key per AI feature
# (support-reply, summarise, classify), and runs key-enforcement smoke checks.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GW_DIR="$ROOT_DIR/platform/addons/gateway"

if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

cat <<'EOF'
=== Resources deployed by make gateway-up ===
1. StorageClass 'gp3' (ebs.csi.aws.com, encrypted, ReclaimPolicy=Delete, Project-tagged)
2. Namespace 'gateway' + Secret 'litellm-secrets' (generated ephemerally or read from .env; never printed)
3. Postgres 17-alpine (digest-pinned) StatefulSet + 10 GiB gp3 PVC on system nodes (~$0.0011/hr EBS)
4. LiteLLM v1.116.0 (digest-pinned) Deployment + Service (ClusterIP :4000) bound to Bedrock Pod Identity role
5. Virtual keys with budgets & rate limits for: support-reply, summarise, classify -> .runtime/gateway-keys.env
=============================================
EOF

kubectl apply -f "$GW_DIR/storageclass-gp3.yaml"
kubectl apply -f "$GW_DIR/namespace.yaml"

# Create or preserve Secret 'litellm-secrets' without echoing any secret value.
if ! kubectl get secret litellm-secrets -n gateway >/dev/null 2>&1; then
  PG_PASS="${LITELLM_POSTGRES_PASSWORD:-$(openssl rand -hex 20)}"
  MASTER_KEY="${LITELLM_MASTER_KEY:-sk-master-$(openssl rand -hex 20)}"
  SALT_KEY="${LITELLM_SALT_KEY:-sk-salt-$(openssl rand -hex 20)}"
  DB_URL="postgresql://litellm:${PG_PASS}@postgres.gateway.svc.cluster.local:5432/litellm"

  kubectl create secret generic litellm-secrets \
    --namespace gateway \
    --from-literal="postgres_password=${PG_PASS}" \
    --from-literal="master_key=${MASTER_KEY}" \
    --from-literal="salt_key=${SALT_KEY}" \
    --from-literal="database_url=${DB_URL}" >/dev/null
  echo "--> Created Secret 'gateway/litellm-secrets'."
else
  echo "--> Secret 'gateway/litellm-secrets' already exists; preserving."
fi

echo "--> Deploying Postgres (10 GiB gp3 PVC) and waiting for Ready..."
kubectl apply -f "$GW_DIR/postgres.yaml"
kubectl rollout status statefulset/postgres -n gateway --timeout=5m

echo "--> Deploying LiteLLM gateway (v1.116.0 digest-pinned) and waiting for Ready..."
kubectl apply -f "$GW_DIR/litellm.yaml"
kubectl rollout status deployment/litellm -n gateway --timeout=8m

echo "--> Provisioning feature virtual keys and verifying key auth + Bedrock Converse..."
uv run --no-project python "$ROOT_DIR/scripts/gateway-keys.py" --namespace gateway

echo ""
echo "=== Gateway ready ==="
echo "Virtual keys saved (chmod 600, gitignored): .runtime/gateway-keys.env"
echo "Reminder: 'make down' deletes PVCs in 'gateway' so no EBS volume is left behind."
