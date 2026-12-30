"""Synthetic DEMO customer catalog, priced plans, features, and prompt builders."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass

from demo_saas import DATA_LABEL


@dataclass(frozen=True)
class Plan:
    name: str
    monthly_price_usd: float


@dataclass(frozen=True)
class Customer:
    customer_id: str
    company_name: str
    plan: Plan
    traffic_weight: float


@dataclass(frozen=True)
class FeatureConfig:
    name: str
    key_env_var: str
    default_model: str
    traffic_weight: float
    max_tokens: int
    retry_prone: bool
    chatty: bool


PLANS: dict[str, Plan] = {
    "Starter": Plan(name="Starter", monthly_price_usd=29.0),
    "Growth": Plan(name="Growth", monthly_price_usd=149.0),
    "Enterprise": Plan(name="Enterprise", monthly_price_usd=799.0),
}

# 15 synthetic DEMO customers with a realistic heavy-hitter skew:
# demo-cust-001 (Enterprise) + demo-cust-003 (Growth heavy user) drive ~50% of load.
CUSTOMERS: tuple[Customer, ...] = (
    Customer("demo-cust-001", "DEMO-Northstar-Logistics", PLANS["Enterprise"], 30.0),
    Customer("demo-cust-002", "DEMO-Cobalt-Health", PLANS["Enterprise"], 10.0),
    Customer("demo-cust-003", "DEMO-Kestrel-Commerce", PLANS["Growth"], 20.0),
    Customer("demo-cust-004", "DEMO-Banyan-Analytics", PLANS["Growth"], 7.0),
    Customer("demo-cust-005", "DEMO-Redwood-Pay", PLANS["Growth"], 6.0),
    Customer("demo-cust-006", "DEMO-Harbor-CRM", PLANS["Growth"], 5.0),
    Customer("demo-cust-007", "DEMO-Summit-HR", PLANS["Growth"], 4.0),
    Customer("demo-cust-008", "DEMO-Pine-Studio", PLANS["Starter"], 3.0),
    Customer("demo-cust-009", "DEMO-Loom-Legal", PLANS["Starter"], 3.0),
    Customer("demo-cust-010", "DEMO-Cinder-Ops", PLANS["Starter"], 2.5),
    Customer("demo-cust-011", "DEMO-Alder-Media", PLANS["Starter"], 2.5),
    Customer("demo-cust-012", "DEMO-Quartz-Edu", PLANS["Starter"], 2.0),
    Customer("demo-cust-013", "DEMO-Saffron-Retail", PLANS["Starter"], 2.0),
    Customer("demo-cust-014", "DEMO-Flint-Supply", PLANS["Starter"], 1.5),
    Customer("demo-cust-015", "DEMO-Spruce-Travel", PLANS["Starter"], 1.5),
)

FEATURES: dict[str, FeatureConfig] = {
    "support-reply": FeatureConfig(
        name="support-reply",
        key_env_var="LITELLM_KEY_SUPPORT_REPLY",
        default_model="vllm-qwen-1.5b",
        traffic_weight=0.50,
        max_tokens=160,
        retry_prone=False,
        chatty=True,
    ),
    "summarise": FeatureConfig(
        name="summarise",
        key_env_var="LITELLM_KEY_SUMMARISE",
        default_model="bedrock-nova-micro",
        traffic_weight=0.15,
        max_tokens=192,
        retry_prone=False,
        chatty=False,
    ),
    "classify": FeatureConfig(
        name="classify",
        key_env_var="LITELLM_KEY_CLASSIFY",
        default_model="bedrock-nova-micro",
        traffic_weight=0.35,
        max_tokens=48,
        retry_prone=True,
        chatty=False,
    ),
}

# Shared policy prefix (~450 tokens) to exercise prefix caching on support-reply.
SUPPORT_SYSTEM_PROMPT = (
    "You are the DEMO SaaS Support Assistant for AcmeCloud (synthetic DEMO dataset). "
    "Follow all policy rules strictly:\n"
    "1. Acknowledge the customer's issue concisely and politely.\n"
    "2. Never promise refunds above $500 without billing-team review.\n"
    "3. Reference SLA response windows: Starter 24h, Growth 8h, Enterprise 1h.\n"
    "4. Provide step-by-step troubleshooting before escalating to Tier-2 engineering.\n"
    "5. Verify workspace region, SSO status, API rate-limit tier, and webhook delivery logs.\n"
    "6. Never expose internal credentials, account IDs, or private customer data.\n"
    "7. Close with one clear next action and expected turnaround time.\n"
    "Policy Reference Appendix: "
    + " ".join(
        f"[POL-{i:02d}] Billing disputes require invoice ID, charge date, and workspace slug."
        for i in range(1, 25)
    )
)

DUPLICATE_TICKETS: tuple[str, ...] = (
    "How do I reset my SAML SSO certificate before it expires tomorrow?",
    "Our webhook deliveries are returning HTTP 429 on invoice.paid events.",
    "Where can I download last month's VAT-compliant billing invoice PDF?",
)

TOPICS: tuple[str, ...] = (
    "API rate limit spike on /v2/orders",
    "SSO SAML assertion clock skew error",
    "delayed webhook retries in us-east-1",
    "monthly seat prorating on Growth plan upgrade",
    "CSV export timeout for 50k audit rows",
    "MFA recovery code reset for admin user",
    "custom domain TLS certificate renewal",
    "sandbox workspace database seed failure",
)


def pick_customer(rng: random.Random) -> Customer:
    weights = [c.traffic_weight for c in CUSTOMERS]
    return rng.choices(CUSTOMERS, weights=weights, k=1)[0]


def pick_feature(rng: random.Random, *, allowed: list[str] | None = None) -> FeatureConfig:
    pool = [FEATURES[name] for name in (allowed or list(FEATURES))]
    weights = [f.traffic_weight for f in pool]
    return rng.choices(pool, weights=weights, k=1)[0]


def build_messages(
    *,
    feature: FeatureConfig,
    customer: Customer,
    mode: str,
    rng: random.Random,
    seq_id: int,
) -> list[dict[str, str]]:
    """Build OpenAI-compatible chat messages for the given feature and mode."""
    if mode == "duplicates":
        ticket = DUPLICATE_TICKETS[seq_id % len(DUPLICATE_TICKETS)]
    else:
        topic = rng.choice(TOPICS)
        ticket = (
            f"[{DATA_LABEL} ticket #{seq_id:05d}] Account {customer.company_name} "
            f"({customer.plan.name}) reports: {topic}. "
            f"Observed error code E-{rng.randint(100, 999)} over the past {rng.randint(5, 90)} minutes."
        )

    if feature.name == "support-reply":
        return [
            {"role": "system", "content": SUPPORT_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"{ticket} Draft a helpful, thorough support reply explaining root-cause checks "
                    "and concrete next steps."
                ),
            },
        ]

    if feature.name == "summarise":
        bullets = " ".join(
            f"Event {i}: latency rose to {120 + (i * 17) % 400}ms on shard {(seq_id + i) % 8} "
            f"with queue depth {5 + (i * 3) % 40}."
            for i in range(1, 16)
        )
        return [
            {
                "role": "system",
                "content": "Summarise the DEMO incident timeline into 3 concise executive bullet points.",
            },
            {"role": "user", "content": f"{ticket}\nTimeline:\n{bullets}"},
        ]

    # classify
    return [
        {
            "role": "system",
            "content": (
                "Classify the DEMO support ticket. Respond ONLY with valid JSON containing "
                'keys "category" (billing|auth|api|infra) and "priority" (p1|p2|p3).'
            ),
        },
        {"role": "user", "content": ticket},
    ]


def prompt_fingerprint(messages: list[dict[str, str]]) -> str:
    canonical = "\n".join(f"{m['role']}:{m['content']}" for m in messages)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
