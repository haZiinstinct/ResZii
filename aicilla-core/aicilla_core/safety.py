"""Safety Gate: enforces explicit user confirmation before any mutating/destructive action."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import uuid
from collections.abc import Callable
from typing import Any

from .models import (
    ActionPlan,
    DeviceFingerprint,
    OperationEngine,
    PreFlightReport,
    utc_now,
)


class SafetyGateError(PermissionError):
    """Raised when a mutating action is attempted without valid Safety Gate approval."""


class SafetyGate:
    """Registry and cryptographic verifier for human-approved ActionPlans."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._secret = secrets.token_bytes(32)
        self._plans: dict[str, ActionPlan] = {}
        self._used_plan_ids: set[str] = set()

    @staticmethod
    def compute_digest(action_type: str, parameters: dict[str, Any]) -> str:
        canonical = json.dumps(
            {"action_type": action_type, "parameters": parameters},
            sort_keys=True,
            default=str,
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    def _mint_token(self, plan_id: str, digest: str) -> str:
        mac = hmac.new(
            self._secret,
            f"{plan_id}:{digest}".encode(),
            hashlib.sha256,
        ).hexdigest()
        return mac

    def create_plan(
        self,
        *,
        action_type: str,
        engine: OperationEngine,
        title: str,
        description: str,
        commands_preview: list[str],
        parameters: dict[str, Any],
        preflight: PreFlightReport,
        destructive: bool = True,
        requires_double_confirm: bool = False,
        source_fingerprints: list[DeviceFingerprint] | None = None,
        target_fingerprints: list[DeviceFingerprint] | None = None,
    ) -> ActionPlan:
        plan_id = f"plan-{uuid.uuid4().hex[:12]}"
        digest = self.compute_digest(action_type, parameters)
        plan = ActionPlan(
            plan_id=plan_id,
            action_type=action_type,
            engine=engine,
            title=title,
            description=description,
            destructive=destructive,
            requires_double_confirm=requires_double_confirm,
            commands_preview=commands_preview,
            parameters=parameters,
            source_fingerprints=source_fingerprints or preflight.source_fingerprints,
            target_fingerprints=target_fingerprints or preflight.target_fingerprints,
            preflight=preflight,
            parameter_digest=digest,
        )
        with self._lock:
            self._plans[plan_id] = plan
        return plan

    def get_plan(self, plan_id: str) -> ActionPlan | None:
        with self._lock:
            return self._plans.get(plan_id)

    def list_pending_plans(self) -> list[ActionPlan]:
        with self._lock:
            return [
                p for pid, p in self._plans.items()
                if not p.approved and pid not in self._used_plan_ids
            ]

    def approve(
        self,
        plan_id: str,
        *,
        approved_by: str = "user",
        allow_preflight_override: bool = False,
    ) -> str:
        """Approve a registered ActionPlan and return a single-use approval token."""
        with self._lock:
            plan = self._plans.get(plan_id)
            if plan is None:
                raise SafetyGateError(f"Unbekannte Plan-ID: {plan_id}")
            if not plan.preflight.passed and not allow_preflight_override:
                errs = "; ".join(i.message for i in plan.preflight.errors)
                raise SafetyGateError(
                    f"Pre-Flight-Prüfung fehlgeschlagen – Freigabe blockiert: {errs}"
                )
            token = self._mint_token(plan.plan_id, plan.parameter_digest)
            plan.approved = True
            plan.approval_token = token
            plan.approved_by = approved_by
            plan.approved_at = utc_now()
            return token

    def reject(self, plan_id: str) -> None:
        with self._lock:
            self._plans.pop(plan_id, None)

    def require_approved(
        self,
        plan_id: str,
        approval_token: str | None,
        *,
        consume: bool = True,
    ) -> ActionPlan:
        """Verify approval token and optionally consume it (single-use) before execution."""
        if not approval_token:
            raise SafetyGateError(
                "Sicherheitsfreigabe erforderlich: Keine gültige Bestätigung (Safety Gate Token) übergeben."
            )
        with self._lock:
            if plan_id in self._used_plan_ids:
                raise SafetyGateError(f"Freigabe-Token für {plan_id} wurde bereits verwendet.")
            plan = self._plans.get(plan_id)
            if plan is None or not plan.approved:
                raise SafetyGateError(f"Aktionsplan {plan_id} existiert nicht oder wurde nicht freigegeben.")
            expected = self._mint_token(plan.plan_id, plan.parameter_digest)
            if not hmac.compare_digest(expected, approval_token):
                raise SafetyGateError("Ungültiges Safety-Gate-Freigabe-Token.")
            if consume:
                self._used_plan_ids.add(plan_id)
            return plan

    @staticmethod
    def format_plan_for_human(plan: ActionPlan) -> str:
        lines = [
            f"=== SAFETY GATE: {plan.title} ({plan.plan_id}) ===",
            f"Aktion:       {plan.action_type} ({'DESTRUKTIV' if plan.destructive else 'SCHREIBEND'})",
            f"Beschreibung: {plan.description}",
        ]
        if plan.source_fingerprints:
            lines.append("Quelle(n):")
            for fp in plan.source_fingerprints:
                lines.append(f"  - {fp.summary_line()}")
        if plan.target_fingerprints:
            lines.append("Ziel(e):")
            for fp in plan.target_fingerprints:
                lines.append(f"  - {fp.summary_line()}")
        lines.append(f"Pre-Flight:   {'BESTANDEN' if plan.preflight.passed else 'FEHLGESCHLAGEN'}")
        for issue in plan.preflight.issues:
            lines.append(f"  [{issue.severity.value.upper()}] {issue.message}")
        if plan.commands_preview:
            lines.append("Geplante Befehle:")
            for cmd in plan.commands_preview:
                lines.append(f"  $ {cmd}")
        return "\n".join(lines)

    def prompt_cli_confirmation(
        self,
        plan: ActionPlan,
        *,
        input_fn: Callable[[str], str] = input,
        print_fn: Callable[[str], None] = print,
    ) -> str | None:
        """Interactive terminal confirmation prompt ([J/n]). Returns approval token or None."""
        print_fn(self.format_plan_for_human(plan))
        if not plan.preflight.passed:
            print_fn("Abbruch: Pre-Flight-Prüfung nicht bestanden.")
            return None

        prompt = "Aktion jetzt ausführen? [J/n]: "
        answer = input_fn(prompt).strip().lower()
        if answer not in {"j", "ja", "y", "yes"}:
            self.reject(plan.plan_id)
            return None

        if plan.requires_double_confirm:
            confirm_word = "LOESCHEN"
            second = input_fn(
                f"WARNUNG: Irreversible Aktion! Bitte '{confirm_word}' zur Bestätigung eingeben: "
            ).strip()
            if second != confirm_word:
                self.reject(plan.plan_id)
                return None

        return self.approve(plan.plan_id, approved_by="cli-user")
