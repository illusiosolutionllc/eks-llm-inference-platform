# LiteLLM Gateway (`platform/addons/gateway/`)

The LiteLLM proxy routes every AI feature request in the platform so every call is authenticated by feature key, attributed to an end customer (`user`), rate-limited, budgeted, and logged to PostgreSQL for spend attribution and `ai-spend-checks`.

## 1. Digest-Pinned Images & Security Controls

Per security rules (LiteLLM's release pipeline was compromised twice in 2026, including tag repointing in October 2026), both gateway images are pinned by immutable SHA-256 digest and enforced in CI (`scripts/validate-manifests.sh`):

| Component | Version | Immutable Reference |
| --- | --- | --- |
| LiteLLM Proxy | `v1.116.0` | `ghcr.io/berriai/litellm:v1.116.0@sha256:3da50b8ad7c69c7188b1da1bde3c42f0b60d87abdf4d931a374e916dfc041c31` |
| PostgreSQL | `17-alpine` | `docker.io/library/postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325` |

- **Cosign verification (LiteLLM `v1.116.0` release):** `cosign verify ghcr.io/berriai/litellm@sha256:3da50b8ad7c69c7188b1da1bde3c42f0b60d87abdf4d931a374e916dfc041c31` (keyless GitHub OIDC).
- **Least-privilege Bedrock IAM via EKS Pod Identity (`platform/terraform/gateway_iam.tf`):** The `gateway/litellm` ServiceAccount is bound to IAM role `eks-llm-inference-litellm-bedrock`, whose inline policy allows ONLY `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream` on ONE foundation model ARN (`arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-micro-v1:0`). Zero static AWS credentials exist in the cluster.
- **Secrets hygiene:** `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, and `DATABASE_URL` live in Kubernetes Secret `gateway/litellm-secrets` (created from `.env` or generated ephemerally by `make gateway-up`, never printed or committed). Message prompt/completion logging is disabled (`turn_off_message_logging: true`).
- **PVC cleanup:** Postgres uses a `10 GiB` `gp3` PVC (`StorageClass/gp3`, encrypted, `reclaimPolicy: Delete`, carrying `Project=eks-llm-inference-platform`). `scripts/down.sh` deletes all non-system PVCs and waits for `0` PersistentVolumes before running `terraform destroy`, preventing orphaned EBS volumes.

## 2. Configured Models & Virtual Keys

| Model Alias | Backend Target | Purpose |
| --- | --- | --- |
| `vllm-qwen-1.5b` | `openai/Qwen/Qwen2.5-1.5B-Instruct` via `http://vllm.inference.svc.cluster.local:8000/v1` | Self-hosted Spot GPU inference on EKS |
| `bedrock-nova-micro` | `bedrock/converse/amazon.nova-micro-v1:0` (`us-east-1`) | Managed small-model API via Bedrock Converse API |

Virtual keys provisioned by `make gateway-up` (`scripts/gateway-keys.py`):

| Feature Key Alias | Budget Cap | RPM Limit | TPM Limit | Customer Attribution |
| --- | ---: | ---: | ---: | --- |
| `support-reply` | `$10.00` | `120` | `150,000` | `user` field (`demo-cust-XXX`) |
| `summarise` | `$10.00` | `60` | `200,000` | `user` field (`demo-cust-XXX`) |
| `classify` | `$5.00` | `240` | `100,000` | `user` field (`demo-cust-XXX`) |

## 3. Verified `v1.116.0` Documentation & Source Checks

Both required handoff checks were verified directly against the official LiteLLM docs and pinned `BerriAI/litellm@v1.116.0` source code on `2026-12-30`:

### 3.1 Do Prometheus metrics work without an Enterprise licence?

- **Answer: Yes for core gateway metrics; Enterprise-only for managed batch/file cost metrics and PagerDuty alerting.**
- Verified in `litellm/integrations/prometheus.py` (`v1.116.0`) and tested live on EKS: enabling `litellm_settings.callbacks: ["prometheus"]` exposes `/metrics` (returning `HTTP 200` with `Authorization: Bearer <LITELLM_MASTER_KEY>`, `HTTP 401` unauthenticated) with open-source counters and histograms including `litellm_spend_metric_total`, `litellm_proxy_total_requests_metric_total`, `litellm_total_tokens_metric_total`, and latency histograms with no Enterprise license key required. Prometheus scrapes `/metrics` using `ServiceMonitor/litellm` with `authorization.credentials` pointing to `monitoring/litellm-metrics-auth`.
- **Resilience design:** Prometheus counters reset when a proxy pod restarts. Therefore, our monitoring stack (`platform/addons/monitoring/`) scrapes LiteLLM `/metrics` via `ServiceMonitor/litellm` **and** connects Grafana directly to LiteLLM's PostgreSQL database (`LiteLLM_SpendLogs` table joined with `LiteLLM_VerificationToken.key_alias`) so spend-by-feature and spend-by-customer panels remain persistent and exact across pod restarts.

### 3.2 Which FOCUS 1.5 columns does LiteLLM's experimental FOCUS export populate?

Verified line-by-line in `litellm/integrations/focus/schema.py`, `database.py`, and `transformer.py` (`v1.116.0`, 50-column `FOCUS_NORMALIZED_SCHEMA`):

| Category | Populated in `v1.116.0` | Null / Missing in `v1.116.0` |
| --- | --- | --- |
| **Costs** | `BilledCost`, `EffectiveCost`, `ListCost`, `ContractedCost`, `PricingCurrencyEffectiveCost`, `BillingCurrency` (`USD`), `PricingCurrency` (`USD`) | `ContractedUnitPrice`, `ListUnitPrice`, `PricingCurrencyContractedUnitPrice`, `PricingCurrencyListUnitPrice` |
| **Billing & Accounts** | `BillingAccountId` (hashed `api_key`), `BillingAccountName` (`api_key_alias`), `BillingAccountType` (`API Key`), `SubAccountId` (`team_id`), `SubAccountName` (`team_alias`), `SubAccountType` (`Team`) | `InvoiceId` |
| **Providers & Service** | `ServiceProviderName`, `HostProviderName`, `InvoiceIssuerName` (`custom_llm_provider`), `ServiceCategory` (`AI and Machine Learning`), `ServiceSubcategory` (`Generative AI`), `ServiceName` (`model_group`), `ResourceId`/`ResourceName`/`ResourceType` (`model`) | `RegionId`, `RegionName`, `AvailabilityZone`, `PricingCategory` |
| **FOCUS 1.5 Requesters** | `PrincipalId` (`user_id`), `CredentialId` (hashed `api_key`), `RequesterDetails` (JSON array with `Principal` and `Credential` entries) | End-user (`end_user`) is not queried by `database.py` (which aggregates from `LiteLLM_DailyUserSpend`) |
| **FOCUS 1.5 AI SKUs & Tokens** | `SkuId` (`provider/model`), `SkuPriceId` (`provider/model/requests`), `SkuPriceDetails` (`{"ModelId": model}` ONLY), `ConsumedQuantity`/`PricingQuantity` (`api_requests`), `ConsumedUnit`/`PricingUnit` (`Requests`) | **`SkuPriceDetails` omits `TokenDirection`, `TokenCacheAction`, `ModelDeveloper`, `ModelFamily`, `ModelVersion`.** Even though `database.py` selects `prompt_tokens`, `completion_tokens`, `cache_creation_input_tokens`, and `cache_read_input_tokens` from `LiteLLM_DailyUserSpend`, `FocusTransformer.transform()` drops all four token columns (neither emitting per-token-direction rows nor placing them in `_TAG_KEYS`). |

**Operational impact (and Week 11 upstream PR candidate):**
Because LiteLLM `v1.116.0`'s FOCUS export drops token direction and prompt-cache hit columns, token-level spend checks (`AISC-001` prompt-cache share, `AISC-002` routing candidate short outputs, `AISC-003` output-heavy spend) require reading LiteLLM's `LiteLLM_SpendLogs` / JSONL exports alongside FOCUS files until `FocusTransformer` emits token-split rows with `SkuPriceDetails.TokenDirection` and `SkuPriceDetails.TokenCacheAction` (tracked for our Week 11 upstream PR to `BerriAI/litellm`).
