# System Design — Telecom Call Intelligence

![Telecom Call Intelligence System Design Diagram](system-design.svg)

- **Editable Whiteboard Source:** [`system-design.excalidraw`](system-design.excalidraw) *(open at [excalidraw.com](excalidraw.com) or with the VS Code / Antigravity Excalidraw extension)*
- **Related Docs:** [`../../ARCHITECTURE.md`](../../ARCHITECTURE.md) · [`../../PRD.md`](../../PRD.md) · [`../../SECURITY.md`](../../SECURITY.md)

---

## Architecture Trade-Offs: Why Design X Over Design Y

| Decision Area | Chosen (X) | Rejected Alternative (Y) | Why X Works Better Here | When You'd Switch to Y |
| :--- | :--- | :--- | :--- | :--- |
| **Orchestration** | 7-node LangGraph `StateGraph` (deterministic edges + quality-gate bypass path) | Open-ended autonomous ReAct agent over the whole pipeline | Production QA requires guaranteed ingestion → PII scan → extraction → quality → aggregation order and auditable outputs even when quality gates fail. | Open-ended exploratory research tasks with unpredictable step sequences. |
| **Field Extraction** | Structured 70-field JSON + mandatory `_cot_reasoning` + targeted ReAct gap-fill loop | Single-shot extraction prompt | Forces reasoning before enum/boolean outputs (reducing hallucination) and recovers missed fields on a focused retry pass instead of re-running everything. | Simple 3–5 field classification where single-shot latency dominates. |
| **Insights Quality** | 3-pass self-reflection (`Analyze → Critique → Synthesize`) grounded in KPI output | Single-pass executive summary | Grades and rewrites generic/platitude recommendations before board-level export so outputs stay tied to extracted numbers. | Real-time agent-assist UI where sub-second latency matters more than synthesis depth. |
| **Cost Governance** | **In-loop + cross-batch `BudgetGuard`** (`orchestrator.py` global `$5.00` ledger capping child batches) | Post-hoc billing check after batch finishes | Prevents retry/gap-fill loops or parallel subprocesses from silently overspending; accounts for cached-token discounts accurately. | Flat-rate self-hosted open-weight inference where per-token API spend is `$0`. |
| **Observability & Audit** | `DecisionLogger` (`decisions_{ts}.json`) + LangSmith node spans + run manifests | Plain console logging | Captures *why* every autonomous route, exclusion, provider fallback, and gap-fill occurred for compliance review and debugging. | Add OpenTelemetry collector + SIEM for multi-tenant enterprise contact centers. |
| **Demo & Packaging** | `render.yaml` (`DEMO_MOCK_ONLY=1`) + non-root `Dockerfile` / mock-mode `docker-compose.yml` | Requiring live API keys + local Python setup just to view the project | Lets reviewers spin up a safe, reproducible container or hosted demo with zero credentials and zero risk of accidental spend. | Production batch processing backed by managed orchestrators (Prefect/Airflow/Temporal). |
