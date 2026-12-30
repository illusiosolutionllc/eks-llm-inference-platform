"""Offline unit tests for demo-saas against a local mock OpenAI-compatible gateway."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from demo_saas import DATA_LABEL
from demo_saas.catalog import CUSTOMERS, FEATURES, PLANS
from demo_saas.generator import render_demo_summary, run_workload


class _MockGatewayState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: list[dict[str, Any]] = []


def _start_mock_gateway(valid_keys: set[str]) -> tuple[ThreadingHTTPServer, str, _MockGatewayState]:
    state = _MockGatewayState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            auth = self.headers.get("Authorization", "")
            token = auth.removeprefix("Bearer ").strip()
            if token not in valid_keys:
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return

            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            with state.lock:
                state.requests.append({"token": token, "payload": payload})

            prompt_tokens = sum(len(m["content"].split()) for m in payload["messages"])
            reply_text = '{"category": "api", "priority": "p2"}'
            resp = {
                "id": "chatcmpl-demo",
                "choices": [{"message": {"role": "assistant", "content": reply_text}}],
                "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": 18},
            }
            encoded = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("x-litellm-response-cost", "0.000012")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}", state


def test_catalog_shape_and_plans() -> None:
    assert 10 <= len(CUSTOMERS) <= 20
    assert len(PLANS) == 3
    assert all(p.monthly_price_usd > 0 for p in PLANS.values())
    assert set(FEATURES) == {"support-reply", "summarise", "classify"}


def test_normal_mode_routes_feature_keys_and_customer_attribution(tmp_path: Path) -> None:
    keys = {
        "support-reply": "sk-demo-support",
        "summarise": "sk-demo-summarise",
        "classify": "sk-demo-classify",
    }
    srv, base_url, state = _start_mock_gateway(set(keys.values()))
    try:
        out_jsonl = tmp_path / "normal.jsonl"
        records = run_workload(
            base_url=base_url,
            feature_keys=keys,
            mode="normal",
            num_requests=24,
            concurrency=4,
            seed=42,
            out_jsonl=out_jsonl,
        )
        assert len(records) == 24
        assert all(r.data_label == DATA_LABEL for r in records)
        assert all(r.status_code == 200 for r in records)
        assert all(r.customer_id.startswith("demo-cust-") for r in records)
        assert len({r.feature for r in records}) >= 2
        assert out_jsonl.is_file()
        assert len(out_jsonl.read_text(encoding="utf-8").splitlines()) == 24

        # Verify every gateway request carried the matching feature key and user field.
        for req in state.requests:
            feat = req["payload"]["metadata"]["feature"]
            assert req["token"] == keys[feat]
            assert req["payload"]["user"].startswith("demo-cust-")
            assert req["payload"]["metadata"]["data_label"] == "DEMO"

        md = render_demo_summary(records)
        assert "DATA LABEL: DEMO" in md
        assert "Spend by Feature (DEMO)" in md
        assert "Top Customers by Spend (DEMO)" in md
    finally:
        srv.shutdown()


def test_retry_storm_mode_grows_context_across_attempts() -> None:
    keys = {
        "support-reply": "sk-demo-support",
        "summarise": "sk-demo-summarise",
        "classify": "sk-demo-classify",
    }
    srv, base_url, _ = _start_mock_gateway(set(keys.values()))
    try:
        records = run_workload(
            base_url=base_url,
            feature_keys=keys,
            mode="retry-storm",
            num_requests=3,
            concurrency=2,
            seed=7,
        )
        assert len(records) == 15  # 3 sessions x 5 retry attempts each
        by_sess: dict[str, list] = {}
        for r in records:
            by_sess.setdefault(r.session_id, []).append(r)
        assert len(by_sess) == 3
        for attempts in by_sess.values():
            attempts.sort(key=lambda r: r.attempt)
            assert [a.attempt for a in attempts] == [1, 2, 3, 4, 5]
            assert attempts[-1].prompt_tokens > attempts[0].prompt_tokens
    finally:
        srv.shutdown()


def test_duplicates_mode_produces_repeated_prompt_fingerprints() -> None:
    keys = {
        "support-reply": "sk-demo-support",
        "summarise": "sk-demo-summarise",
        "classify": "sk-demo-classify",
    }
    srv, base_url, _ = _start_mock_gateway(set(keys.values()))
    try:
        records = run_workload(
            base_url=base_url,
            feature_keys=keys,
            mode="duplicates",
            num_requests=18,
            concurrency=3,
            seed=99,
        )
        assert len(records) == 18
        unique_fps = {r.prompt_sha256 for r in records}
        assert len(unique_fps) < len(records)
    finally:
        srv.shutdown()
