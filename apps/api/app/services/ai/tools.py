"""Deterministic tools the AI layer can call.

Tool-calling turns the calculation engines into functions a model can pick:
the provider layer sends each tool's JSON schema, the model names a tool and
supplies arguments, and the engine — not the model — produces the answer. The
engine's own disclaimer travels with the result, and the model is only
summarising output it did not compute.

Every handler here is a pure function over its pydantic request model. Nothing
touches the database, so a model can call `limitation_period` without the agent
holding a transaction open around it.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Callable

from pydantic import BaseModel

from app.tools.claim_interest.models import ClaimInterestCalculationRequest
from app.tools.claim_interest.service import calculate_claim_interest
from app.tools.court_fee.models import CourtFeeCalculationRequest
from app.tools.court_fee.service import calculate_court_fee
from app.tools.legal_deadline.models import LegalDeadlineRequest
from app.tools.legal_deadline.service import calculate_deadline
from app.tools.limitation_period.models import LimitationPeriodRequest
from app.tools.limitation_period.service import calculate_limitation_period


def jsonable(value: Any) -> Any:
    """Recursively make a tool result safe for JSON and for the model's eyes."""
    if isinstance(value, BaseModel):
        return jsonable(value.model_dump())
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(item) for item in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        # Money is exact; a float would smear it.
        return str(value)
    if isinstance(value, Enum):
        return value.value
    return value


@dataclass(frozen=True)
class ToolSpec:
    """One callable tool described in OpenAI function-calling terms.

    `requires_approval` marks tools the model may propose but not run: anything
    with side effects or external reach (case lookup, corpus search against
    live sources). Pure internal arithmetic engines leave it False and run
    automatically. The loop holds an approval-required call and never executes
    it — the model must answer without it.
    """

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any]], dict[str, Any]]
    requires_approval: bool = False

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def _limitation_period(arguments: dict[str, Any]) -> dict[str, Any]:
    return jsonable(calculate_limitation_period(LimitationPeriodRequest.model_validate(arguments)))


def _legal_deadline(arguments: dict[str, Any]) -> dict[str, Any]:
    return jsonable(calculate_deadline(LegalDeadlineRequest.model_validate(arguments)))


def _claim_interest(arguments: dict[str, Any]) -> dict[str, Any]:
    return jsonable(calculate_claim_interest(ClaimInterestCalculationRequest.model_validate(arguments)))


def _court_fee(arguments: dict[str, Any]) -> dict[str, Any]:
    return jsonable(calculate_court_fee(CourtFeeCalculationRequest.model_validate(arguments)))


LIMITATION_PERIOD = ToolSpec(
    name="limitation_period",
    description=(
        "Calculates when a limitation period expires: adds a period to a trigger date and "
        "optionally rolls a weekend or holiday expiry to the next business day. It does not "
        "choose which limitation statute applies or decide when the cause of action accrued."
    ),
    parameters={
        "type": "object",
        "properties": {
            "trigger_date": {
                "type": "string",
                "format": "date",
                "description": "Date the period runs from, ISO yyyy-mm-dd.",
            },
            "period_value": {
                "type": "integer",
                "description": "Length of the period in the unit below.",
            },
            "period_unit": {
                "type": "string",
                "enum": ["days", "weeks", "months", "years"],
            },
            "extension_periods": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"days": {"type": "integer"}, "reason": {"type": "string"}},
                    "required": ["days"],
                },
                "description": "User-supplied extension days already conceded or recorded.",
            },
            "expiry_adjustment": {
                "type": "string",
                "enum": ["none", "next_business_day"],
                "description": "Whether an expiry falling on a weekend or excluded date rolls forward.",
            },
            "excluded_dates": {
                "type": "array",
                "items": {"type": "string", "format": "date"},
                "description": "Court holidays or other excluded dates, ISO yyyy-mm-dd.",
            },
            "weekend_weekdays": {
                "type": "array",
                "items": {"type": "integer", "minimum": 0, "maximum": 6},
                "description": "Weekday indices treated as non-business, 0=Monday..6=Sunday.",
            },
        },
        "required": ["trigger_date", "period_value", "period_unit"],
    },
    handler=_limitation_period,
)

LEGAL_DEADLINE = ToolSpec(
    name="legal_deadline",
    description=(
        "Counts a procedural deadline from a start date in calendar or business days, "
        "optionally rolling a non-business due date forward. It only counts; it does not "
        "decide which rule imposes the deadline."
    ),
    parameters={
        "type": "object",
        "properties": {
            "start_date": {"type": "string", "format": "date", "description": "ISO yyyy-mm-dd."},
            "days": {"type": "integer", "description": "Days in the deadline, 0..3650."},
            "count_mode": {
                "type": "string",
                "enum": ["calendar_days", "business_days"],
                "description": "Whether every day counts or only business days.",
            },
            "include_start_date": {
                "type": "boolean",
                "description": "Whether the start date itself counts as day one.",
            },
            "roll_if_non_business": {
                "type": "boolean",
                "description": "Whether a due date on a weekend/holiday rolls to the next business day.",
            },
            "excluded_dates": {
                "type": "array",
                "items": {"type": "string", "format": "date"},
                "description": "Holidays to skip when counting business days.",
            },
            "weekend_weekdays": {
                "type": "array",
                "items": {"type": "integer", "minimum": 0, "maximum": 6},
            },
        },
        "required": ["start_date", "days"],
    },
    handler=_legal_deadline,
)

CLAIM_INTEREST = ToolSpec(
    name="claim_interest",
    description=(
        "Calculates simple or compound interest on a principal between two dates with a "
        "day-count convention, including principal adjustments. Returns an exact breakdown "
        "and the total claimable amount."
    ),
    parameters={
        "type": "object",
        "properties": {
            "principal": {
                "type": "number",
                "description": "Outstanding principal at the start date.",
            },
            "annual_rate_percent": {"type": "number", "description": "Annual rate in percent, e.g. 12 for 12%."},
            "start_date": {"type": "string", "format": "date"},
            "end_date": {"type": "string", "format": "date"},
            "method": {"type": "string", "enum": ["simple", "compound"]},
            "day_count_convention": {
                "type": "string",
                "enum": ["actual_365", "actual_366", "actual_360", "actual_actual", "30_360"],
            },
            "compounding_frequency": {
                "type": "string",
                "enum": ["annual", "semiannual", "quarterly", "monthly", "daily"],
            },
            "principal_adjustments": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "date": {"type": "string", "format": "date"},
                        "amount": {"type": "number", "description": "Negative for payments/credits."},
                        "note": {"type": "string"},
                    },
                    "required": ["date", "amount"],
                },
            },
            "currency": {"type": "string", "minLength": 3, "maxLength": 3},
        },
        "required": ["principal", "annual_rate_percent", "start_date", "end_date"],
    },
    handler=_claim_interest,
)

COURT_FEE = ToolSpec(
    name="court_fee",
    description=(
        "Calculates court fees against a rule pack: fixed or progressive slabs, minimum and "
        "maximum floors, additional fees and rounding. Needs the rule pack id, the filing "
        "date and the claim value."
    ),
    parameters={
        "type": "object",
        "properties": {
            "rule_pack_id": {"type": "string", "description": "Id of the court-fee rule pack to apply."},
            "filing_date": {"type": "string", "format": "date", "description": "ISO yyyy-mm-dd."},
            "claim_value": {"type": "number", "description": "Claim amount the fee is calculated on."},
            "include_additional_fee_codes": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional additional-fee codes to include.",
            },
        },
        "required": ["rule_pack_id", "filing_date"],
    },
    handler=_court_fee,
)


REGISTRY: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (LIMITATION_PERIOD, LEGAL_DEADLINE, CLAIM_INTEREST, COURT_FEE)
}


def get_tool(name: str) -> ToolSpec | None:
    return REGISTRY.get(name)


def resolve_tools(names: list[str] | tuple[str, ...] | None) -> list[ToolSpec]:
    if not names:
        return []
    resolved = [REGISTRY[name] for name in names if name in REGISTRY]
    missing = [name for name in names if name not in REGISTRY]
    if missing:
        raise ValueError(f"Unknown tool(s): {', '.join(missing)}")
    return resolved
