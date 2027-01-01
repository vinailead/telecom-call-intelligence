"""Read-only health summary over the run manifests ExportAgent already writes.

Deliberately derives from ``run_manifest_*.json`` rather than defining a second
run-summary file: two sources describing the same run would drift.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from pipeline.config import BUDGET_USD, MIN_PASS_RATE, OUTPUT_DIR, QUALITY_WARN_RATE


def _decimal_or_zero(value: Any) -> Decimal:
    try:
        return Decimal(str(value)) if value is not None else Decimal("0")
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def _per_task_cost_usd(total_cost_usd: Decimal, n_analyzed: int) -> float:
    if n_analyzed <= 0:
        return 0.0
    return float(
        (total_cost_usd / Decimal(n_analyzed)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    )


def _avg_time_per_task_s(manifest: Mapping[str, Any], n_analyzed: int) -> float | None:
    direct = manifest.get("avg_time_per_task_s")
    if direct is not None:
        return round(float(direct), 2)
    runtime = manifest.get("runtime_seconds")
    if runtime is not None and n_analyzed > 0:
        return round(float(runtime) / n_analyzed, 2)
    return None


@dataclass(frozen=True)
class RunHealth:
    run_timestamp: str
    pipeline_version: str
    n_requested: int
    n_analyzed: int
    n_failed: int
    qa_verdict: str
    qa_avg_score: float | None
    data_quality_pass_rate_pct: float | None
    total_cost_usd: float
    cost_per_task_usd: float
    avg_time_per_task_s: float | None
    insights_source: str
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def summarize_manifest(manifest: Mapping[str, Any]) -> RunHealth:
    dq = manifest.get("data_quality_pass_rate_pct")
    token_usage = manifest.get("token_usage") or {}
    total_cost = _decimal_or_zero(token_usage.get("total_cost_usd"))
    cost = float(total_cost)
    n_analyzed = int(manifest.get("n_analyzed") or 0)
    n_failed = int(manifest.get("n_failed") or 0)
    source = str(manifest.get("insights_source") or "unknown")

    flags: list[str] = []
    if dq is not None:
        if dq < MIN_PASS_RATE * 100:
            flags.append("data_quality_below_min")
        elif dq < QUALITY_WARN_RATE * 100:
            flags.append("data_quality_below_warn")
    if n_failed:
        flags.append("failed_calls")
    if source == "rule_based_fallback":
        flags.append("insights_rule_based_fallback")
    if cost > BUDGET_USD:
        flags.append("over_budget")

    return RunHealth(
        run_timestamp=str(manifest.get("run_timestamp", "")),
        pipeline_version=str(manifest.get("pipeline_version", "")),
        n_requested=int(manifest.get("n_requested") or 0),
        n_analyzed=n_analyzed,
        n_failed=n_failed,
        qa_verdict=str(manifest.get("qa_verdict", "")),
        qa_avg_score=manifest.get("qa_avg_score"),
        data_quality_pass_rate_pct=dq,
        total_cost_usd=cost,
        cost_per_task_usd=_per_task_cost_usd(total_cost, n_analyzed),
        avg_time_per_task_s=_avg_time_per_task_s(manifest, n_analyzed),
        insights_source=source,
        flags=flags,
    )


def build_scorecard(
    manifest: Mapping[str, Any],
    *,
    benchmark: str = "telecom_call_intelligence",
    task_unit: str = "call",
    api_available: bool = True,
) -> dict[str, Any]:
    """Build a canonical 3-axis Pareto scorecard (Intelligence, Time/Task, Cost/Task)."""
    health = summarize_manifest(manifest)
    token_usage = manifest.get("token_usage") or {}
    model = str(manifest.get("model") or token_usage.get("model") or "unknown")
    provider = str(manifest.get("provider") or token_usage.get("provider") or "unknown")
    return {
        "benchmark": benchmark,
        "task_unit": task_unit,
        "generated_at": health.run_timestamp[:10] if health.run_timestamp else "",
        "runs": [
            {
                "model": model,
                "provider": provider,
                "api_available": api_available,
                "intelligence_score": health.qa_avg_score,
                "time_per_task_s": health.avg_time_per_task_s,
                "cost_per_task_usd": health.cost_per_task_usd,
                "n_tasks": health.n_analyzed,
                "notes": f"pipeline v{health.pipeline_version}" if health.pipeline_version else "",
            }
        ],
    }


def latest_manifest(output_dir: Path | None = None) -> dict[str, Any] | None:
    # Resolved at call time so tests (and config overrides) can redirect OUTPUT_DIR.
    directory = output_dir if output_dir is not None else OUTPUT_DIR
    candidates = sorted(directory.glob("run_manifest_*.json"))
    if not candidates:
        return None
    return json.loads(candidates[-1].read_text(encoding="utf-8"))


def main() -> int:
    manifest = latest_manifest()
    if manifest is None:
        print(f"No run_manifest_*.json found in {OUTPUT_DIR}/")
        return 1
    print(json.dumps(summarize_manifest(manifest).to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
