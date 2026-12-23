#!/usr/bin/env bash
set -euo pipefail

# Validates Kubernetes & Karpenter manifests with kubeconform (using exact
# OpenAPI schemas extracted from the pinned Karpenter 1.15.4 CRDs) and enforces
# hard platform guardrails (spot-only GPU, <= 8 vCPUs, required tags, digest-pinned images).

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KARPENTER_CHART_VERSION="1.15.4"
NVIDIA_DEVICE_PLUGIN_VERSION="0.20.2"

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/k8s-validate-XXXXXX")"
cleanup() {
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

SCHEMA_DIR="$TMP_DIR/crd-schemas"
mkdir -p "$SCHEMA_DIR"

echo "--> Extracting OpenAPI JSON schemas from Karpenter ${KARPENTER_CHART_VERSION} CRDs..."
helm show crds oci://public.ecr.aws/karpenter/karpenter --version "$KARPENTER_CHART_VERSION" > "$TMP_DIR/karpenter-crds.yaml"

uv run --no-project --with pyyaml python - "$TMP_DIR/karpenter-crds.yaml" "$SCHEMA_DIR" <<'PY'
import json
import os
import sys
import yaml

crd_path, out_dir = sys.argv[1], sys.argv[2]
with open(crd_path, "r", encoding="utf-8") as fh:
    docs = [d for d in yaml.safe_load_all(fh) if d]

for doc in docs:
    if doc.get("kind") != "CustomResourceDefinition":
        continue
    group = doc["spec"]["group"]
    kind = doc["spec"]["names"]["kind"].lower()
    for version in doc["spec"]["versions"]:
        ver = version["name"]
        schema = version["schema"]["openAPIV3Schema"]
        dest = os.path.join(out_dir, f"{kind}_{ver}.json")
        with open(dest, "w", encoding="utf-8") as out:
            json.dump(schema, out)
        dest_group = os.path.join(out_dir, f"{group}_{kind}_{ver}.json")
        with open(dest_group, "w", encoding="utf-8") as out:
            json.dump(schema, out)
PY

echo "--> Validating Karpenter manifests and Gate G0 smoke test with kubeconform..."
kubeconform -strict -summary \
  -schema-location default \
  -schema-location "${SCHEMA_DIR}/{{ .ResourceKind }}_{{ .ResourceAPIVersion }}.json" \
  "$ROOT_DIR/platform/karpenter/ec2nodeclass-gpu.yaml" \
  "$ROOT_DIR/platform/karpenter/nodepool-gpu-spot.yaml" \
  "$ROOT_DIR/scripts/g0-gpu-smoke-test.yaml"

echo "--> Rendering & validating Karpenter ${KARPENTER_CHART_VERSION} Helm templates..."
helm template karpenter oci://public.ecr.aws/karpenter/karpenter \
  --version "$KARPENTER_CHART_VERSION" \
  --namespace kube-system \
  --values "$ROOT_DIR/platform/karpenter/values.yaml" \
  --set settings.clusterName=eks-llm-inference \
  --set settings.clusterEndpoint=https://example.invalid \
  --set settings.interruptionQueue=eks-llm-inference \
  > "$TMP_DIR/karpenter-rendered.yaml"

kubeconform -strict -summary \
  -schema-location default \
  -schema-location "${SCHEMA_DIR}/{{ .ResourceKind }}_{{ .ResourceAPIVersion }}.json" \
  "$TMP_DIR/karpenter-rendered.yaml"

echo "--> Rendering & validating NVIDIA device plugin ${NVIDIA_DEVICE_PLUGIN_VERSION} Helm templates..."
helm repo add nvdp https://nvidia.github.io/k8s-device-plugin >/dev/null 2>&1 || true
helm template nvidia-device-plugin nvdp/nvidia-device-plugin \
  --version "$NVIDIA_DEVICE_PLUGIN_VERSION" \
  --namespace nvidia-device-plugin \
  --values "$ROOT_DIR/platform/addons/nvidia-device-plugin/values.yaml" \
  > "$TMP_DIR/nvidia-dp-rendered.yaml"

kubeconform -strict -summary \
  -schema-location default \
  "$TMP_DIR/nvidia-dp-rendered.yaml"

echo "--> Linting & validating local vLLM Helm chart (default + 2 models x 4 instance profiles)..."
helm lint --strict "$ROOT_DIR/platform/charts/vllm"
helm template vllm "$ROOT_DIR/platform/charts/vllm" --namespace inference > "$TMP_DIR/vllm-default.yaml"
helm template vllm "$ROOT_DIR/platform/charts/vllm" --namespace inference \
  -f "$ROOT_DIR/platform/charts/vllm/values-g5-2xl.yaml" \
  --set model.id=Qwen/Qwen2.5-1.5B-Instruct > "$TMP_DIR/vllm-g5-2xl-1.5b.yaml"
helm template vllm "$ROOT_DIR/platform/charts/vllm" --namespace inference \
  -f "$ROOT_DIR/platform/charts/vllm/values-g6-2xl.yaml" \
  --set model.id=Qwen/Qwen2.5-1.5B-Instruct > "$TMP_DIR/vllm-g6-2xl-1.5b.yaml"
helm template vllm "$ROOT_DIR/platform/charts/vllm" --namespace inference \
  -f "$ROOT_DIR/platform/charts/vllm/values-g5xl.yaml" \
  --set model.id=Qwen/Qwen2.5-1.5B-Instruct > "$TMP_DIR/vllm-g5xl-1.5b.yaml"
helm template vllm "$ROOT_DIR/platform/charts/vllm" --namespace inference \
  -f "$ROOT_DIR/platform/charts/vllm/values-g5xl.yaml" \
  --set model.id=Qwen/Qwen2.5-3B-Instruct > "$TMP_DIR/vllm-g5xl-3b.yaml"
helm template vllm "$ROOT_DIR/platform/charts/vllm" --namespace inference \
  -f "$ROOT_DIR/platform/charts/vllm/values-g6xl.yaml" \
  --set model.id=Qwen/Qwen2.5-1.5B-Instruct > "$TMP_DIR/vllm-g6xl-1.5b.yaml"
helm template vllm "$ROOT_DIR/platform/charts/vllm" --namespace inference \
  -f "$ROOT_DIR/platform/charts/vllm/values-g6xl.yaml" \
  --set model.id=Qwen/Qwen2.5-3B-Instruct > "$TMP_DIR/vllm-g6xl-3b.yaml"
kubeconform -strict -summary \
  -schema-location default \
  "$TMP_DIR/vllm-default.yaml" \
  "$TMP_DIR/vllm-g5-2xl-1.5b.yaml" \
  "$TMP_DIR/vllm-g6-2xl-1.5b.yaml" \
  "$TMP_DIR/vllm-g5xl-1.5b.yaml" \
  "$TMP_DIR/vllm-g5xl-3b.yaml" \
  "$TMP_DIR/vllm-g6xl-1.5b.yaml" \
  "$TMP_DIR/vllm-g6xl-3b.yaml"

echo "--> Checking hard platform policy invariants (spot-first, <=8 vCPUs, tags, digest pinning)..."
uv run --no-project --with pyyaml python - \
  "$ROOT_DIR/platform/karpenter/nodepool-gpu-spot.yaml" \
  "$ROOT_DIR/platform/karpenter/ec2nodeclass-gpu.yaml" \
  "$ROOT_DIR/scripts/g0-gpu-smoke-test.yaml" \
  "$TMP_DIR/karpenter-rendered.yaml" \
  "$TMP_DIR/nvidia-dp-rendered.yaml" \
  "$TMP_DIR/vllm-default.yaml" <<'PY'
import sys
import yaml

np_path, nc_path, smoke_path, karpenter_rendered, nvdp_rendered, vllm_rendered = sys.argv[1:7]

with open(np_path, encoding="utf-8") as fh:
    np = yaml.safe_load(fh)

reqs = {r["key"]: r for r in np["spec"]["template"]["spec"]["requirements"]}
cap = reqs.get("karpenter.sh/capacity-type", {})
allowed_caps = set(cap.get("values", []))
assert cap.get("operator") == "In" and "spot" in allowed_caps and allowed_caps <= {"spot", "on-demand"}, (
    f"GPU NodePool must include spot and only allow spot/on-demand fallback, got: {cap}"
)
inst = reqs.get("node.kubernetes.io/instance-type", {})
assert inst.get("operator") == "In" and set(inst.get("values", [])) <= {
    "g5.2xlarge",
    "g6.2xlarge",
    "g5.xlarge",
    "g6.xlarge",
}, f"GPU NodePool instance types must be subset of g5/g6 xlarge or 2xlarge, got: {inst}"
cpu_limit = int(str(np["spec"]["limits"]["cpu"]))
assert cpu_limit <= 8, f"GPU NodePool limits.cpu must be <= 8, got: {cpu_limit}"

with open(nc_path, encoding="utf-8") as fh:
    nc = yaml.safe_load(fh)
tags = nc["spec"].get("tags", {})
expected_tags = {
    "Project": "eks-llm-inference-platform",
    "Owner": "illusio",
    "ManagedBy": "karpenter",
}
for k, v in expected_tags.items():
    assert tags.get(k) == v, f"EC2NodeClass tag {k} must be {v!r}, got {tags.get(k)!r}"

def collect_images(path):
    imgs = []
    with open(path, encoding="utf-8") as fh:
        for doc in yaml.safe_load_all(fh):
            if not doc:
                continue
            spec = doc.get("spec", {})
            if doc.get("kind") in {"Deployment", "DaemonSet", "StatefulSet", "Job"}:
                pod_spec = spec.get("template", {}).get("spec", {})
            elif doc.get("kind") == "Pod":
                pod_spec = spec
            else:
                continue
            for section in ("initContainers", "containers"):
                for c in pod_spec.get(section) or []:
                    imgs.append((path, doc.get("metadata", {}).get("name"), c["image"]))
    return imgs

for manifest in (smoke_path, karpenter_rendered, nvdp_rendered, vllm_rendered):
    images = collect_images(manifest)
    assert images, f"Expected at least one container image in {manifest}"
    for path, name, img in images:
        assert "@sha256:" in img, f"Unpinned container image in {path} ({name}): {img}"
        print(f"    OK digest-pinned image: {img}")

print("All policy invariants passed.")
PY
