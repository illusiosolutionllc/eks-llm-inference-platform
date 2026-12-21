"""Pure parsers, duration calculators, schema validator, and report renderer for cold-start runs."""

from __future__ import annotations

import json
import re
import statistics
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

COLD_START_SCHEMA_PATH = Path(__file__).with_name("cold-start.schema.json")

_TS_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)\s+(.*)$")
_GO_DUR_PART_RE = re.compile(r"(\d+(?:\.\d+)?)(ns|us|µs|ms|s|m|h)")
_PULLED_DUR_RE = re.compile(r"Successfully pulled image .*? in ([0-9a-zA-Zµ.]+)")
_PULLED_SIZE_RE = re.compile(r"Image size:\s*(\d+)\s*bytes")

_WEIGHTS_DL_RE = re.compile(r"Time spent downloading weights for .*?:\s*([0-9.]+)\s*seconds")
_CHECKPOINT_GIB_RE = re.compile(r"Checkpoint size:\s*([0-9.]+)\s*GiB")
_WEIGHTS_LOAD_RE = re.compile(r"Loading weights took\s*([0-9.]+)\s*seconds")
_MODEL_LOAD_RE = re.compile(r"Model loading took\s*[0-9.]+\s*GiB memory and\s*([0-9.]+)\s*seconds")
_COMPILE_START_RE = re.compile(r"Starting torch\.compile")
_COMPILE_END_RE = re.compile(
    r"torch\.compile and initial profiling/warmup run together took\s*([0-9.]+)\s*s"
)
_ENGINE_INIT_RE = re.compile(r"init engine .*? took\s*([0-9.]+)\s*s")
_STARTUP_COMPLETE_RE = re.compile(r"Application startup complete\.")


def parse_rfc3339(ts: str | None) -> datetime | None:
    """Parse RFC3339 / RFC3339Nano UTC timestamp into timezone-aware datetime."""
    if not ts:
        return None
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if "." in s:
        head, tail = s.split(".", 1)
        tz_idx = max(tail.find("+"), tail.find("-"))
        frac, tz = (tail[:tz_idx], tail[tz_idx:]) if tz_idx != -1 else (tail, "")
        frac = (frac[:6]).ljust(6, "0")
        s = f"{head}.{frac}{tz}"
    return datetime.fromisoformat(s).astimezone(UTC)


def format_rfc3339(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    dt_utc = dt.astimezone(UTC)
    if dt_utc.microsecond:
        return dt_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def diff_seconds(start_ts: str | None, end_ts: str | None) -> float | None:
    """Compute non-negative elapsed seconds (rounded to 3 decimals) from two UTC timestamps."""
    dt_start = parse_rfc3339(start_ts)
    dt_end = parse_rfc3339(end_ts)
    if dt_start is None or dt_end is None:
        return None
    delta = (dt_end - dt_start).total_seconds()
    return round(max(0.0, delta), 3)


def parse_go_duration(raw: str) -> float:
    """Parse Go duration strings like '5m23.733s', '1h2m3.4s', '42.1s', '500ms' into seconds."""
    units = {
        "ns": 1e-9,
        "us": 1e-6,
        "µs": 1e-6,
        "ms": 1e-3,
        "s": 1.0,
        "m": 60.0,
        "h": 3600.0,
    }
    matches = _GO_DUR_PART_RE.findall(raw)
    if not matches or "".join(f"{v}{u}" for v, u in matches) != raw:
        raise ValueError(f"Unrecognized Go duration: {raw!r}")
    total = sum(float(val) * units[unit] for val, unit in matches)
    return round(total, 3)


def parse_pulled_event_message(message: str) -> tuple[float, int | None, bool]:
    """Return (kubelet_pull_seconds, image_size_bytes, already_present) from a Pulled event."""
    if "already present on machine" in message:
        return 0.0, None, True
    dur_m = _PULLED_DUR_RE.search(message)
    size_m = _PULLED_SIZE_RE.search(message)
    pull_s = parse_go_duration(dur_m.group(1)) if dur_m else 0.0
    size_bytes = int(size_m.group(1)) if size_m else None
    return pull_s, size_bytes, False


def extract_event_timestamp(event: dict[str, Any]) -> str | None:
    """Extract highest-precision UTC timestamp from a Kubernetes Event object."""
    series = event.get("series") or {}
    for candidate in (
        event.get("eventTime"),
        series.get("lastObservedTime"),
        event.get("firstTimestamp"),
        event.get("lastTimestamp"),
        (event.get("metadata") or {}).get("creationTimestamp"),
    ):
        if candidate:
            return str(candidate)
    return None


def extract_condition_time(
    obj: dict[str, Any] | None, cond_type: str, required_status: str = "True"
) -> str | None:
    if not obj:
        return None
    for cond in (obj.get("status") or {}).get("conditions") or []:
        if cond.get("type") == cond_type and cond.get("status") == required_status:
            return cond.get("lastTransitionTime")
    return None


def extract_probe_settings(container: dict[str, Any]) -> dict[str, dict[str, Any] | None]:
    """Extract startup, readiness, and liveness probe configs from a Pod container spec."""
    out: dict[str, dict[str, Any] | None] = {}
    for key, spec_key in (
        ("startup", "startupProbe"),
        ("readiness", "readinessProbe"),
        ("liveness", "livenessProbe"),
    ):
        probe = container.get(spec_key)
        if not probe:
            out[key] = None
            continue
        http_get = probe.get("httpGet") or {}
        out[key] = {
            "path": str(http_get.get("path", "")),
            "port": http_get.get("port", 8000),
            "initialDelaySeconds": int(probe.get("initialDelaySeconds", 0)),
            "periodSeconds": int(probe.get("periodSeconds", 10)),
            "timeoutSeconds": int(probe.get("timeoutSeconds", 1)),
            "failureThreshold": int(probe.get("failureThreshold", 3)),
            "successThreshold": int(probe.get("successThreshold", 1)),
        }
    return out


def parse_vllm_logs(log_text: str) -> dict[str, Any]:
    """Parse `kubectl logs --timestamps` output from vLLM v0.35.0 into UTC timestamps & durations."""
    parsed: dict[str, Any] = {
        "weights_download_start": None,
        "weights_download_end": None,
        "weights_download_s": None,
        "model_checkpoint_size_gib": None,
        "weights_loaded": None,
        "weights_load_s": None,
        "torch_compile_start": None,
        "torch_compile_end": None,
        "torch_compile_s": None,
        "engine_init_done": None,
        "engine_init_s": None,
        "application_startup_complete": None,
    }

    for raw_line in log_text.splitlines():
        m = _TS_PREFIX_RE.match(raw_line.strip())
        if not m:
            continue
        ts_str, msg = m.group(1), m.group(2)

        dl_m = _WEIGHTS_DL_RE.search(msg)
        if dl_m:
            dl_s = float(dl_m.group(1))
            dl_end = parse_rfc3339(ts_str)
            parsed["weights_download_end"] = ts_str
            parsed["weights_download_s"] = round(dl_s, 3)
            if dl_end is not None:
                parsed["weights_download_start"] = format_rfc3339(
                    dl_end - timedelta(seconds=dl_s)
                )
            continue

        cp_m = _CHECKPOINT_GIB_RE.search(msg)
        if cp_m:
            parsed["model_checkpoint_size_gib"] = float(cp_m.group(1))
            continue

        wl_m = _WEIGHTS_LOAD_RE.search(msg)
        if wl_m:
            parsed["weights_loaded"] = ts_str
            parsed["weights_load_s"] = round(float(wl_m.group(1)), 3)
            continue

        ml_m = _MODEL_LOAD_RE.search(msg)
        if ml_m and parsed["weights_loaded"] is None:
            parsed["weights_loaded"] = ts_str
            parsed["weights_load_s"] = round(float(ml_m.group(1)), 3)
            continue

        if _COMPILE_START_RE.search(msg) and parsed["torch_compile_start"] is None:
            parsed["torch_compile_start"] = ts_str
            continue

        ce_m = _COMPILE_END_RE.search(msg)
        if ce_m:
            parsed["torch_compile_end"] = ts_str
            parsed["torch_compile_s"] = round(float(ce_m.group(1)), 3)
            continue

        ei_m = _ENGINE_INIT_RE.search(msg)
        if ei_m:
            parsed["engine_init_done"] = ts_str
            parsed["engine_init_s"] = round(float(ei_m.group(1)), 3)
            continue

        if _STARTUP_COMPLETE_RE.search(msg):
            parsed["application_startup_complete"] = ts_str
            continue

    return parsed


def compute_durations(
    *,
    scenario: str,
    timestamps_utc: dict[str, str | None],
    kubelet_image_pull_s: float | None,
    vllm_parsed: dict[str, Any],
) -> dict[str, float | None]:
    """Derive all four cold-start parts, gaps, probe share, and total from UTC timestamps."""
    is_fresh = scenario == "fresh-node"
    image_pull_s = (
        diff_seconds(timestamps_utc["image_pulling"], timestamps_utc["image_pulled"])
        if timestamps_utc.get("image_pulling")
        else (0.0 if kubelet_image_pull_s == 0.0 else kubelet_image_pull_s)
    )
    weights_dl_to_loaded = diff_seconds(
        timestamps_utc.get("weights_download_start"),
        timestamps_utc.get("weights_loaded"),
    )

    return {
        "gap_pod_created_to_nodeclaim_s": (
            diff_seconds(timestamps_utc.get("pod_created"), timestamps_utc.get("nodeclaim_created"))
            if is_fresh
            else None
        ),
        "node_ready_s": (
            diff_seconds(timestamps_utc.get("nodeclaim_created"), timestamps_utc.get("node_ready"))
            if is_fresh
            else None
        ),
        "gap_node_ready_to_pod_scheduled_s": (
            diff_seconds(timestamps_utc.get("node_ready"), timestamps_utc.get("pod_scheduled"))
            if is_fresh
            else None
        ),
        "gap_pod_created_to_pod_scheduled_s": diff_seconds(
            timestamps_utc.get("pod_created"), timestamps_utc.get("pod_scheduled")
        ),
        "image_pull_s": image_pull_s,
        "kubelet_image_pull_s": kubelet_image_pull_s,
        "gap_image_pulled_to_container_created_s": diff_seconds(
            timestamps_utc.get("image_pulled"), timestamps_utc.get("container_created")
        ),
        "gap_container_created_to_started_s": diff_seconds(
            timestamps_utc.get("container_created"), timestamps_utc.get("container_started")
        ),
        "weights_download_s": vllm_parsed.get("weights_download_s"),
        "weights_load_s": vllm_parsed.get("weights_load_s"),
        "weights_download_to_loaded_s": weights_dl_to_loaded,
        "torch_compile_s": vllm_parsed.get("torch_compile_s"),
        "engine_init_s": vllm_parsed.get("engine_init_s"),
        "engine_ready_s": diff_seconds(
            timestamps_utc.get("container_started"), timestamps_utc.get("pod_ready")
        ),
        "startup_complete_to_pod_ready_s": diff_seconds(
            timestamps_utc.get("application_startup_complete"), timestamps_utc.get("pod_ready")
        ),
        "total_pod_created_to_ready_s": diff_seconds(
            timestamps_utc.get("pod_created"), timestamps_utc.get("pod_ready")
        ),
    }


def load_cold_start_schema() -> dict[str, Any]:
    with COLD_START_SCHEMA_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_cold_start_result(payload: dict[str, Any]) -> None:
    validator = Draft202012Validator(load_cold_start_schema(), format_checker=FormatChecker())
    validator.validate(payload)


def _fmt_s(val: float | None) -> str:
    return "—" if val is None else f"{val:.1f}s"


def _fmt_ms(val: float | None) -> str:
    return "—" if val is None else f"{val:.1f} ms"


def _fmt_med_minmax(values: list[float]) -> str:
    if not values:
        return "—"
    med = statistics.median(values)
    lo = min(values)
    hi = max(values)
    return f"{med:.1f}s ({lo:.1f}–{hi:.1f}s)"


def _fmt_med_minmax_ms(values: list[float]) -> str:
    if not values:
        return "—"
    med = statistics.median(values)
    lo = min(values)
    hi = max(values)
    return f"{med:.1f} ms ({lo:.1f}–{hi:.1f} ms)"


def render_cold_start_markdown(
    runs: list[dict[str, Any]],
    *,
    results_rel_dir: str,
) -> str:
    """Render bench/cold-start.md directly from raw cold-start JSON records."""
    sorted_runs = sorted(
        runs,
        key=lambda r: (
            {"fresh-node": 0, "warm-node": 1, "warm-node-s3-mountpoint": 2}.get(r["scenario"], 9),
            r["run_index"],
            r["run_id"],
        ),
    )

    first_ok = next((r for r in sorted_runs if r["outcome"] == "ok"), sorted_runs[0] if sorted_runs else None)
    lines: list[str] = [
        "# Cold-Start Baseline (`bench/cold-start.md`)",
        "",
        "> **Baseline note:** The **`fresh-node`** runs below are the measured **\"before\" baseline** for the website's 8-minute cold-start figure (zero GPU nodes → Karpenter node launch → ~10 GB image pull → Hugging Face weights download → cold `torch.compile` → `/health` Ready). Every cold-start figure must name its scenario (`fresh-node`, `warm-node`, or `warm-node-s3-mountpoint`).",
        "",
    ]

    if first_ok:
        art = first_ok["artifact"]
        prov = first_ok["provenance"]
        probes = art["probes"]
        img_gb = (
            f"{art['image_size_bytes'] / (1024**3):.2f} GiB ({art['image_size_bytes']:,} bytes)"
            if art.get("image_size_bytes") is not None
            else "unknown"
        )
        mod_gb = (
            f"{art['model_size_bytes'] / (1024**3):.2f} GiB ({art['model_size_bytes']:,} bytes)"
            if art.get("model_size_bytes") is not None
            else (
                f"{art['model_checkpoint_size_gib']:.2f} GiB"
                if art.get("model_checkpoint_size_gib") is not None
                else "unknown"
            )
        )
        lines.extend(
            [
                "## Test Configuration",
                f"- **Instance type:** `{prov['instance_type']}` ({prov.get('gpu_name') or 'GPU'}, region `{prov['region']}`, AMI `{prov.get('ami_id') or 'n/a'}`)",
                f"- **vLLM image:** `{art['image_digest']}` — size `{img_gb}`",
                f"- **Model:** `{art['model_id']}` (revision `{art.get('model_revision') or 'n/a'}`) — size `{mod_gb}`",
                f"- **Chart:** `platform/charts/vllm` `{art['chart_version']}` (unchanged baseline; compile cache = `{art['compile_cache']}`, weights cache = `{art['weights_cache']}`)",
                f"- **Probes:** startup `{probes['startup']}`, readiness `{probes['readiness']}`, liveness `{probes['liveness']}`",
                f"- **Raw JSON files:** `{results_rel_dir}/`",
                "",
            ]
        )

    lines.extend(
        [
            "## Per-Run Breakdown (UTC API & Log Timestamps)",
            "",
            "Columns show the four main parts (**Node Ready**, **Image Pull**, **Weights DL→Loaded**, **Engine Ready**), the gaps (**Pod→NodeClaim**, **Node Ready→Scheduled**, **Container Created→Started**, **Startup Complete→Pod Ready** probe share), **Total** (`Pod Created → Pod Ready`), and **First-Request TTFT** (streaming `/v1/chat/completions` right after `/health` Ready). *Note: Weights DL→Loaded and Startup Complete→Pod Ready occur inside Engine Ready (`Container Started → Pod Ready`).*",
            "",
            "| Scenario & Run | Outcome | Cap | Pod→NC | Node Ready | Node→Sched | Image Pull (kubelet) | Ctn Create→Start | Weights DL→Load | Engine Ready | Startup→Ready (Probe) | **Total (Pod→Ready)** | **1st Req TTFT** | Raw File |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )

    for r in sorted_runs:
        d = r["durations_s"]
        fr = r.get("first_request") or {}
        raw_link = f"`{r['run_id']}.json`"
        pull_str = (
            _fmt_s(d["kubelet_image_pull_s"])
            if d.get("kubelet_image_pull_s") is not None
            else _fmt_s(d.get("image_pull_s"))
        )
        lines.append(
            "| "
            + " | ".join(
                [
                    f"`{r['scenario']}` #{r['run_index']}",
                    r["outcome"],
                    r["provenance"].get("capacity_type") or "—",
                    _fmt_s(d.get("gap_pod_created_to_nodeclaim_s")),
                    _fmt_s(d.get("node_ready_s")),
                    _fmt_s(d.get("gap_node_ready_to_pod_scheduled_s")),
                    pull_str,
                    _fmt_s(d.get("gap_container_created_to_started_s")),
                    _fmt_s(d.get("weights_download_to_loaded_s")),
                    _fmt_s(d.get("engine_ready_s")),
                    _fmt_s(d.get("startup_complete_to_pod_ready_s")),
                    f"**{_fmt_s(d.get('total_pod_created_to_ready_s'))}**",
                    f"**{_fmt_ms(fr.get('ttft_ms'))}**",
                    raw_link,
                ]
            )
            + " |"
        )

    lines.extend(
        [
            "",
            "## Scenario Summary — Median (Min–Max)",
            "",
            "| Scenario | Valid Runs | Node Ready | Image Pull | Weights DL→Load | Engine Ready | Probe Share | **Total (Pod→Ready)** | **1st Req TTFT** |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )

    for scen in ("fresh-node", "warm-node", "warm-node-s3-mountpoint"):
        ok_runs = [r for r in sorted_runs if r["scenario"] == scen and r["outcome"] == "ok"]
        if not ok_runs:
            continue

        def _vals(field: str, _runs: list[dict[str, Any]] = ok_runs) -> list[float]:
            return [
                float(r["durations_s"][field])
                for r in _runs
                if r["durations_s"].get(field) is not None
            ]

        pull_vals = [
            float(
                r["durations_s"]["kubelet_image_pull_s"]
                if r["durations_s"].get("kubelet_image_pull_s") is not None
                else r["durations_s"]["image_pull_s"]
            )
            for r in ok_runs
            if (
                r["durations_s"].get("kubelet_image_pull_s") is not None
                or r["durations_s"].get("image_pull_s") is not None
            )
        ]
        ttft_vals = [
            float(r["first_request"]["ttft_ms"])
            for r in ok_runs
            if r.get("first_request") and r["first_request"].get("ttft_ms") is not None
        ]

        lines.append(
            "| "
            + " | ".join(
                [
                    f"`{scen}`",
                    str(len(ok_runs)),
                    _fmt_med_minmax(_vals("node_ready_s")),
                    _fmt_med_minmax(pull_vals),
                    _fmt_med_minmax(_vals("weights_download_to_loaded_s")),
                    _fmt_med_minmax(_vals("engine_ready_s")),
                    _fmt_med_minmax(_vals("startup_complete_to_pod_ready_s")),
                    f"**{_fmt_med_minmax(_vals('total_pod_created_to_ready_s'))}**",
                    f"**{_fmt_med_minmax_ms(ttft_vals)}**",
                ]
            )
            + " |"
        )

    lines.append("")
    return "\n".join(lines)
