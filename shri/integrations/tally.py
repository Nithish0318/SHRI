"""Optional local TallyPrime XML adapter with strict validation and reconciliation."""

from __future__ import annotations

import re
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Protocol
from xml.etree import ElementTree as ET

from pydantic import Field

from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolSpec


class TallyTransport(Protocol):
    """Transport abstraction for sending XML payloads to a local TallyPrime endpoint."""

    def post_xml(self, endpoint: str, xml_payload: str, *, timeout_seconds: float = 5.0) -> str: ...


class UrllibTallyTransport:
    """Default local HTTP transport for TallyPrime XML server."""

    def post_xml(self, endpoint: str, xml_payload: str, *, timeout_seconds: float = 5.0) -> str:
        req = urllib.request.Request(
            endpoint,
            data=xml_payload.encode("utf-8"),
            headers={"Content-Type": "application/xml; charset=utf-8"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                raw_bytes: bytes = resp.read()
                return raw_bytes.decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise TimeoutError(f"Tally transport error: {type(exc).__name__}") from exc


@dataclass(frozen=True, slots=True)
class LedgerDraft:
    """Validated accounting ledger creation draft."""

    ledger_name: str
    company_name: str
    group_name: str
    opening_balance: Decimal
    direction: str  # "Dr" | "Cr"
    currency: str = "INR"
    as_of_date: str = ""  # YYYYMMDD or YYYY-MM-DD

    def preview_text(self) -> str:
        amt = f"{self.opening_balance:,.2f}".rstrip("0").rstrip(".")
        return (
            f"Create Tally ledger '{self.ledger_name}' in company '{self.company_name}' "
            f"| Group: {self.group_name} | Opening: {self.currency} {amt} {self.direction}"
        )


def _build_envelope(
    request_type: str, request_id: str, body_builder: object | None = None
) -> ET.Element:
    env = ET.Element("ENVELOPE")
    header = ET.SubElement(env, "HEADER")
    ET.SubElement(header, "TALLYREQUEST").text = request_type
    ET.SubElement(header, "TYPE").text = str(request_id)
    body = ET.SubElement(env, "BODY")
    if callable(body_builder):
        body_builder(body)
    return env


def build_export_request_xml(report_name: str, company_name: str | None = None) -> str:
    """Build a safe XML Export request using ElementTree (never string interpolation)."""
    env = ET.Element("ENVELOPE")
    header = ET.SubElement(env, "HEADER")
    ET.SubElement(header, "TALLYREQUEST").text = "Export Data"
    body = ET.SubElement(env, "BODY")
    export_data = ET.SubElement(body, "EXPORTDATA")
    req_desc = ET.SubElement(export_data, "REQUESTDESC")
    ET.SubElement(req_desc, "REPORTNAME").text = report_name
    static_vars = ET.SubElement(req_desc, "STATICVARIABLES")
    ET.SubElement(static_vars, "SVEXPORTFORMAT").text = "$$SysName:XML"
    if company_name:
        ET.SubElement(static_vars, "SVCURRENTCOMPANY").text = company_name
    return ET.tostring(env, encoding="unicode")


def build_create_ledger_xml(draft: LedgerDraft, *, operation_id: str) -> str:
    """Build a safe XML Import Data request for ledger creation."""
    env = ET.Element("ENVELOPE")
    header = ET.SubElement(env, "HEADER")
    ET.SubElement(header, "TALLYREQUEST").text = "Import Data"
    body = ET.SubElement(env, "BODY")
    import_data = ET.SubElement(body, "IMPORTDATA")
    req_desc = ET.SubElement(import_data, "REQUESTDESC")
    ET.SubElement(req_desc, "REPORTNAME").text = "All Masters"
    static_vars = ET.SubElement(req_desc, "STATICVARIABLES")
    ET.SubElement(static_vars, "SVCURRENTCOMPANY").text = draft.company_name
    ET.SubElement(static_vars, "SHRIOPERATIONID").text = operation_id

    req_data = ET.SubElement(import_data, "REQUESTDATA")
    tally_msg = ET.SubElement(req_data, "TALLYMESSAGE", {"xmlns:UDF": "TallyUDF"})
    ledger = ET.SubElement(tally_msg, "LEDGER", {"NAME": draft.ledger_name, "ACTION": "Create"})
    ET.SubElement(ledger, "NAME").text = draft.ledger_name
    ET.SubElement(ledger, "PARENT").text = draft.group_name
    # Tally convention: Debit opening balance is negative, Credit is positive
    signed_amount = -draft.opening_balance if draft.direction == "Dr" else draft.opening_balance
    ET.SubElement(ledger, "OPENINGBALANCE").text = str(signed_amount)
    if draft.as_of_date:
        ET.SubElement(ledger, "ASOFDATE").text = draft.as_of_date
    return ET.tostring(env, encoding="unicode")


_TALLY_LEDGER_CMD_RE = re.compile(
    r"^(?P<name>.+?)\s+(?:(?P<role>customer|vendor|supplier|bank|cash|expense|income)\s+)?"
    r"ledger\s+(?:create|add|make)(?:\s+pannu)?(?:\s*,\s*|\s+)?"
    r"(?:opening\s+(?P<amount>[\d,]+(?:\.\d+)?)\s*(?P<dir>debit|credit|dr|cr)?)?$",
    re.IGNORECASE,
)


def parse_ledger_command(text: str) -> dict[str, str]:
    """Parse a natural Tanglish/English ledger creation command without guessing missing Dr/Cr."""
    m = _TALLY_LEDGER_CMD_RE.match(text.strip())
    if not m:
        return {}
    out: dict[str, str] = {"ledger_name": m.group("name").strip()}
    if m.group("role"):
        role = m.group("role").lower()
        out["group_hint"] = {
            "customer": "Sundry Debtors",
            "vendor": "Sundry Creditors",
            "supplier": "Sundry Creditors",
            "bank": "Bank Accounts",
            "cash": "Cash-in-Hand",
            "expense": "Indirect Expenses",
            "income": "Indirect Incomes",
        }.get(role, "")
    if m.group("amount"):
        out["opening_amount"] = m.group("amount").replace(",", "")
    if m.group("dir"):
        d = m.group("dir").lower()
        out["direction"] = "Dr" if d in {"debit", "dr"} else "Cr"
    return out


@dataclass(slots=True)
class TallyClient:
    """Configured local TallyPrime client with strict company, group, and reconciliation checks."""

    endpoint: str = "http://127.0.0.1:9000"
    enabled: bool = False
    transport: TallyTransport = field(default_factory=UrllibTallyTransport)
    recorded_operations: dict[str, str] = field(default_factory=dict)

    def _parse_xml(self, raw: str) -> ET.Element:
        try:
            return ET.fromstring(raw)
        except ET.ParseError as exc:
            raise ValueError(f"Malformed Tally XML response: {exc}") from exc

    @staticmethod
    def _check_response_errors(root: ET.Element) -> str | None:
        for tag in ("LINEERROR", "ERROR", "ERRORS"):
            for el in root.iter(tag):
                txt = (el.text or "").strip()
                if txt and txt != "0":
                    return txt
        return None

    def health_and_company(self) -> tuple[bool, str]:
        """Verify Tally XML endpoint health and read back the active company name."""
        if not self.enabled:
            return False, "Tally integration is disabled in Settings."
        xml_req = build_export_request_xml("List of Companies")
        try:
            from shri.core.cancellation import checkpoint

            checkpoint()
            raw = self.transport.post_xml(self.endpoint, xml_req)
            root = self._parse_xml(raw)
        except (TimeoutError, ValueError) as exc:
            return False, str(exc)
        err = self._check_response_errors(root)
        if err:
            return False, f"Tally error: {err}"
        for tag in ("SVCURRENTCOMPANY", "COMPANYNAME", "NAME"):
            el = root.find(f".//{tag}")
            if el is not None and (el.text or "").strip():
                return True, (el.text or "").strip()
        return False, "No active company selected in TallyPrime."

    def list_groups(self, company_name: str) -> list[str]:
        """Fetch actual group names from the active Tally company."""
        xml_req = build_export_request_xml("List of Groups", company_name=company_name)
        raw = self.transport.post_xml(self.endpoint, xml_req)
        root = self._parse_xml(raw)
        err = self._check_response_errors(root)
        if err:
            raise ValueError(err)
        groups: list[str] = []
        for el in root.iter("GROUP"):
            name = el.attrib.get("NAME") or (el.findtext("NAME") or "").strip()
            if name:
                groups.append(name)
        if not groups:
            for el in root.iter("DSPACCNAME"):
                name = (el.findtext("DSPDISPNAME") or "").strip()
                if name:
                    groups.append(name)
        return groups

    def lookup_ledger(self, ledger_name: str, company_name: str) -> dict[str, str] | None:
        """Exact ledger lookup by name in the specified company."""
        xml_req = build_export_request_xml("List of Ledgers", company_name=company_name)
        raw = self.transport.post_xml(self.endpoint, xml_req)
        root = self._parse_xml(raw)
        err = self._check_response_errors(root)
        if err:
            raise ValueError(err)
        for el in root.iter("LEDGER"):
            name = (el.attrib.get("NAME") or el.findtext("NAME") or "").strip()
            if name == ledger_name:
                parent = (el.findtext("PARENT") or "").strip()
                bal = (
                    el.findtext("CLOSINGBALANCE") or el.findtext("OPENINGBALANCE") or "0"
                ).strip()
                return {"name": name, "group": parent, "balance": bal}
        return None

    def validate_draft(
        self,
        *,
        ledger_name: str,
        company_name: str,
        group_name: str,
        opening_amount: str,
        direction: str,
        as_of_date: str = "",
    ) -> tuple[LedgerDraft | None, str]:
        """Validate all ledger fields against live company data without writing."""
        if not self.enabled:
            return None, "Tally integration is disabled."
        if not ledger_name.strip():
            return None, "Ledger name is required."
        if direction not in {"Dr", "Cr"}:
            return None, "Opening balance direction (Dr or Cr) is required."
        try:
            amount = Decimal(opening_amount.replace(",", "").strip())
        except InvalidOperation:
            return None, f"Invalid decimal amount: '{opening_amount}'."
        if amount < 0:
            return None, "Opening balance must be non-negative (use Dr/Cr for direction)."
        if as_of_date and not re.fullmatch(r"\d{8}|\d{4}-\d{2}-\d{2}", as_of_date):
            return None, f"Invalid date format '{as_of_date}'. Use YYYYMMDD or YYYY-MM-DD."

        ok, active_company = self.health_and_company()
        if not ok:
            return None, active_company
        if active_company != company_name:
            return (
                None,
                f"Active company mismatch: expected '{company_name}', found '{active_company}'.",
            )

        groups = self.list_groups(company_name)
        if group_name not in groups:
            return None, f"Group '{group_name}' not found in company '{company_name}'."

        existing = self.lookup_ledger(ledger_name, company_name)
        if existing is not None:
            return None, f"Duplicate ledger: '{ledger_name}' already exists in '{company_name}'."

        return (
            LedgerDraft(
                ledger_name=ledger_name,
                company_name=company_name,
                group_name=group_name,
                opening_balance=amount,
                direction=direction,
                as_of_date=as_of_date,
            ),
            "ok",
        )

    def submit_ledger(self, draft: LedgerDraft) -> tuple[ActionStatus, str, str]:
        """Recheck active company, record operation ID, submit XML, and verify by readback."""
        if not self.enabled:
            return ActionStatus.DENIED, "tally_disabled", "Tally integration is disabled."

        ok, active_company = self.health_and_company()
        if not ok:
            return ActionStatus.FAILED, "tally_unavailable", active_company
        if active_company != draft.company_name:
            return (
                ActionStatus.FAILED,
                "company_changed",
                f"Aborted: active company changed to '{active_company}'.",
            )

        op_id = uuid.uuid4().hex[:16]
        self.recorded_operations[op_id] = draft.ledger_name
        xml_req = build_create_ledger_xml(draft, operation_id=op_id)
        try:
            from shri.core.cancellation import checkpoint

            checkpoint()
            raw = self.transport.post_xml(self.endpoint, xml_req)
        except TimeoutError:
            return (
                ActionStatus.UNKNOWN,
                f"timeout_after_submit:{op_id}",
                f"Submission timed out (op={op_id}). "
                f"Reconcile ledger '{draft.ledger_name}' before retrying.",
            )

        try:
            root = self._parse_xml(raw)
        except ValueError as exc:
            return ActionStatus.UNKNOWN, f"malformed_reply:{op_id}", str(exc)

        err = self._check_response_errors(root)
        if err:
            return ActionStatus.FAILED, f"tally_error:{op_id}", f"Tally rejected creation: {err}"

        created_el = root.find(".//CREATED")
        if created_el is not None and (created_el.text or "").strip() == "0":
            return ActionStatus.FAILED, f"not_created:{op_id}", "Tally reported CREATED=0."

        # Independent readback verification
        readback = self.lookup_ledger(draft.ledger_name, draft.company_name)
        if readback is None:
            return (
                ActionStatus.UNKNOWN,
                f"readback_missing:{op_id}",
                f"Tally accepted request (op={op_id}), but ledger readback could not confirm it.",
            )
        return (
            ActionStatus.VERIFIED,
            f"created:{op_id}:{readback['name']}",
            f"Verified ledger '{readback['name']}' in '{draft.company_name}' "
            f"({readback['group']}).",
        )


class TallyStatusArgs(StrictToolArgs):
    endpoint: str = Field(default="http://127.0.0.1:9000", max_length=256)


class TallyLookupArgs(StrictToolArgs):
    ledger_name: str = Field(min_length=1, max_length=200)
    company_name: str = Field(min_length=1, max_length=200)


class TallyLedgerArgs(StrictToolArgs):
    ledger_name: str = Field(min_length=1, max_length=200)
    company_name: str = Field(min_length=1, max_length=200)
    group_name: str = Field(min_length=1, max_length=200)
    opening_amount: str = Field(min_length=1, max_length=40)
    direction: str = Field(pattern=r"^(Dr|Cr)$")
    as_of_date: str = Field(default="", max_length=20)


def build_tally_tools(client: TallyClient) -> list[ToolSpec]:
    """Build all 4 TallyPrime ToolSpecs bound to a shared TallyClient."""

    def _status_exec(_args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        ok, msg = client.health_and_company()
        if not ok:
            return ActionStatus.FAILED, "tally_unavailable", msg
        return (
            ActionStatus.VERIFIED,
            f"company={msg}",
            f"TallyPrime connected. Active company: {msg}.",
        )

    def _lookup_exec(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, TallyLookupArgs)
        if not client.enabled:
            return ActionStatus.DENIED, "tally_disabled", "Tally integration is disabled."
        res = client.lookup_ledger(args.ledger_name, args.company_name)
        if res is None:
            return ActionStatus.VERIFIED, "not_found", f"Ledger '{args.ledger_name}' not found."
        return (
            ActionStatus.VERIFIED,
            f"ledger={res['name']}",
            f"Ledger '{res['name']}' | Group: {res['group']} | Balance: {res['balance']}",
        )

    def _draft_exec(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, TallyLedgerArgs)
        draft, msg = client.validate_draft(
            ledger_name=args.ledger_name,
            company_name=args.company_name,
            group_name=args.group_name,
            opening_amount=args.opening_amount,
            direction=args.direction,
            as_of_date=args.as_of_date,
        )
        if draft is None:
            return ActionStatus.FAILED, "validation_failed", msg
        return ActionStatus.VERIFIED, "draft_valid", draft.preview_text()

    def _submit_preview(args: StrictToolArgs) -> str:
        assert isinstance(args, TallyLedgerArgs)
        return (
            f"POST Tally ledger '{args.ledger_name}' in '{args.company_name}' "
            f"(Group: {args.group_name}, Opening: INR {args.opening_amount} {args.direction})"
        )

    def _submit_exec(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, TallyLedgerArgs)
        draft, msg = client.validate_draft(
            ledger_name=args.ledger_name,
            company_name=args.company_name,
            group_name=args.group_name,
            opening_amount=args.opening_amount,
            direction=args.direction,
            as_of_date=args.as_of_date,
        )
        if draft is None:
            return ActionStatus.FAILED, "validation_failed", msg
        return client.submit_ledger(draft)

    return [
        ToolSpec(
            name="tally_status",
            description="Check TallyPrime XML health and active company.",
            args_model=TallyStatusArgs,
            risk=RiskLevel.LOW_RISK,
            category="tally",
            timeout_seconds=8.0,
            preview=lambda _a: "Check TallyPrime health and active company",
            execute=_status_exec,
        ),
        ToolSpec(
            name="tally_lookup",
            description="Look up an exact ledger in TallyPrime.",
            args_model=TallyLookupArgs,
            risk=RiskLevel.LOW_RISK,
            category="tally",
            timeout_seconds=8.0,
            preview=lambda a: (
                f"Lookup ledger '{a.ledger_name}'" if isinstance(a, TallyLookupArgs) else "Lookup"
            ),
            execute=_lookup_exec,
        ),
        ToolSpec(
            name="tally_create_ledger_draft",
            description="Validate and preview a TallyPrime ledger creation draft.",
            args_model=TallyLedgerArgs,
            risk=RiskLevel.MEDIUM_RISK,
            category="tally",
            timeout_seconds=10.0,
            preview=_submit_preview,
            execute=_draft_exec,
        ),
        ToolSpec(
            name="tally_submit_ledger",
            description="Submit a validated TallyPrime ledger creation after approval.",
            args_model=TallyLedgerArgs,
            risk=RiskLevel.HIGH_RISK,
            category="tally",
            timeout_seconds=12.0,
            preview=_submit_preview,
            execute=_submit_exec,
        ),
    ]
