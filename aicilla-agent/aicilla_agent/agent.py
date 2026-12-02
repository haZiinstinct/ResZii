"""AI Rescue Commander agent orchestrator with automatic Read-Only diagnosis & Safety Gate pause."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from aicilla_core import ActionPlan, AiCillaEngine, JobResult, ProgressEvent
from aicilla_llm import ChatMessage, LLMProvider

from .tools import ToolRegistry

SYSTEM_PROMPT = """Du bist der AI Rescue Commander von AI-Cilla – einem hochzuverlässigen Linux-Live-Rettungs-, Backup- und Klon-System.

Sicherheits- und Arbeitsregeln:
1. Führe Read-Only-Diagnosetools (`inspect_storage`, `check_health`, `inspect_boot`, `inspect_clonezilla_image`, `rsync_dry_run`) selbstständig aus, bevor du Aktionen vorschlägst.
2. Nenne bei jedem Datenträger-Vorschlag immer eindeutig Gerät (`/dev/...`), Modell, Seriennummer, Kapazität und UUID.
3. Jede schreibende oder destruktive Aktion (`run_rsync_backup`, `run_clonezilla_job`, `repair_bootloader`, `manage_partitions`, `recover_data`, `mount_targets`, `reset_password`, `secure_wipe`) erzeugt einen Safety-Gate-Aktionsplan (`awaiting_approval`) und wird erst nach expliziter Freigabe des Benutzers ausgeführt.
4. Wenn ein Laufwerk SMART-Fehler oder I/O-Fehler meldet, warne deutlich und empfehle Read-Only-Zugriff bzw. `ddrescue` mit Mapfile.
5. Antworte klar, präzise und strukturiert in der Sprache des Benutzers (Standard: Deutsch).
"""


@dataclass
class ToolExecutionRecord:
    tool_name: str
    arguments: dict[str, Any]
    category: str
    result_summary: dict[str, Any]


@dataclass
class AgentTurnResult:
    reply: str
    tool_records: list[ToolExecutionRecord] = field(default_factory=list)
    pending_plans: list[ActionPlan] = field(default_factory=list)
    executed_jobs: list[JobResult] = field(default_factory=list)


class RescueAgent:
    """Orchestrates LLM reasoning, Read-Only diagnostics, and human-approved Safety Gate execution."""

    def __init__(
        self,
        engine: AiCillaEngine,
        provider: LLMProvider | None = None,
        *,
        max_tool_rounds: int = 8,
    ) -> None:
        self.engine = engine
        self.provider = provider
        self.registry = ToolRegistry(engine)
        self.max_tool_rounds = max_tool_rounds
        self.history: list[ChatMessage] = [
            ChatMessage(role="system", content=SYSTEM_PROMPT)
        ]

    def set_provider(self, provider: LLMProvider | None) -> None:
        self.provider = provider

    def reset_conversation(self) -> None:
        self.history = [ChatMessage(role="system", content=SYSTEM_PROMPT)]

    def chat(
        self,
        user_message: str,
        *,
        on_tool_event: Callable[[ToolExecutionRecord], None] | None = None,
        approval_callback: Callable[[ActionPlan], str | None] | None = None,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> AgentTurnResult:
        """Process one user turn.

        If `approval_callback` is provided (e.g. CLI `[J/n]` prompt), pending ActionPlans are
        presented inline and executed immediately when approved.
        If `approval_callback` is None (e.g. GUI async cards), pending ActionPlans are returned in
        `AgentTurnResult.pending_plans` so the user can approve them with 1 click.
        """
        self.history.append(ChatMessage(role="user", content=user_message))
        tool_records: list[ToolExecutionRecord] = []
        pending_plans: list[ActionPlan] = []
        executed_jobs: list[JobResult] = []

        if self.provider is None:
            reply = (
                "AI-Cilla läuft aktuell im **Offline-Modus** (kein KI-Provider angemeldet).\n"
                "Du kannst alle Backup-, rsync-, Clonezilla- und Systemrettungs-Tools direkt manuell in der GUI "
                "oder über `aicilla-cli` nutzen, oder dich unter *Einstellungen / Login* optional mit Claude "
                "oder einem OpenAI-kompatiblen Endpoint verbinden."
            )
            self.history.append(ChatMessage(role="assistant", content=reply))
            return AgentTurnResult(reply=reply)

        tool_defs = self.registry.get_definitions()

        for _ in range(self.max_tool_rounds):
            response = self.provider.complete(self.history, tools=tool_defs)
            self.history.append(
                ChatMessage(
                    role="assistant",
                    content=response.content,
                    tool_calls=response.tool_calls,
                )
            )

            if not response.tool_calls:
                return AgentTurnResult(
                    reply=response.content,
                    tool_records=tool_records,
                    pending_plans=pending_plans,
                    executed_jobs=executed_jobs,
                )

            for tc in response.tool_calls:
                outcome = self.registry.call_tool(tc.name, tc.arguments)
                payload = outcome.payload

                if outcome.pending_plan is not None:
                    if approval_callback is not None:
                        token = approval_callback(outcome.pending_plan)
                        if token:
                            job = self.registry.execute_approved_plan(
                                outcome.pending_plan.plan_id,
                                token,
                                on_progress=on_progress,
                                on_log=on_log,
                                cancel_event=cancel_event,
                            )
                            executed_jobs.append(job)
                            payload = {
                                "status": "executed",
                                "plan_id": outcome.pending_plan.plan_id,
                                "job_result": job.model_dump(mode="json"),
                            }
                        else:
                            payload = {
                                "status": "rejected_by_user",
                                "plan_id": outcome.pending_plan.plan_id,
                                "message": "Der Benutzer hat die Aktion im Safety Gate abgelehnt.",
                            }
                    else:
                        pending_plans.append(outcome.pending_plan)

                rec = ToolExecutionRecord(
                    tool_name=tc.name,
                    arguments=tc.arguments,
                    category=outcome.category,
                    result_summary=payload,
                )
                tool_records.append(rec)
                if on_tool_event:
                    on_tool_event(rec)

                self.history.append(
                    ChatMessage(
                        role="tool",
                        tool_call_id=tc.id,
                        tool_name=tc.name,
                        content=json.dumps(payload, ensure_ascii=False, default=str)[:16000],
                    )
                )

        fallback_reply = "Maximale Tool-Schritte erreicht. Bitte prüfe die angezeigten Ergebnisse oder offenen Safety-Gate-Pläne."
        return AgentTurnResult(
            reply=fallback_reply,
            tool_records=tool_records,
            pending_plans=pending_plans,
            executed_jobs=executed_jobs,
        )

    def approve_and_execute(
        self,
        plan_id: str,
        *,
        approved_by: str = "gui-user",
        allow_preflight_override: bool = False,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
        secret_password: str | None = None,
    ) -> JobResult:
        """One-click approval & execution helper for GUI Safety-Gate cards."""
        token = self.engine.safety_gate.approve(
            plan_id,
            approved_by=approved_by,
            allow_preflight_override=allow_preflight_override,
        )
        return self.registry.execute_approved_plan(
            plan_id,
            token,
            on_progress=on_progress,
            on_log=on_log,
            cancel_event=cancel_event,
            secret_password=secret_password,
        )
