"""Plain-language messages for rejected forms.

FastAPI's default answer to a bad form is a 422 with a machine-readable list,
which the apps can only show as "Request failed (422)". This turns it into one
sentence a nurse or receptionist can act on, e.g. "BP systolic must be between
40 and 300.", and keeps the field names in ``errors`` so a screen can mark the
box that's wrong.
"""

import annotated_types
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import schemas

LABELS = {
    "bp_systolic": "BP systolic", "bp_diastolic": "BP diastolic", "pulse": "Pulse",
    "temperature_c": "Temperature", "resp_rate": "Breathing rate", "spo2": "Oxygen saturation (SpO2)",
    "weight_kg": "Weight", "height_cm": "Height", "glucose_mmol": "Glucose",
    "first_name": "First name", "last_name": "Surname", "date_of_birth": "Date of birth",
    "id_number": "ID number", "mobile_number": "Cellphone number", "email": "Email",
    "sick_note_days": "Sick note days", "amount_cents": "Amount", "unit_cents": "Price",
    "quantity": "Quantity", "duration_minutes": "Length of the appointment", "starts_at": "Appointment time",
    "first_day": "First day off", "last_day": "Last day off",
    "start_time": "Start time", "end_time": "End time", "slot_minutes": "Length of a visit",
    "password": "Password", "reason": "Reason", "data_base64": "File", "code": "Code",
    "sent_on": "Date sent", "paid_on": "Payment date", "paid_cents": "Amount paid",
    "covers_cents": "What the scheme covers",
    "copay_cents": "Co-payment", "approved_cents": "Approved amount", "follow_up_on": "Follow-up date",
    "how_to_claim": "How to claim", "to_name": "Who the letter is to", "items": "List of claims",
}


def _bounds() -> dict[str, tuple[float | None, float | None]]:
    """Lowest and highest allowed value of every numeric field in the schemas."""
    out: dict[str, tuple[float | None, float | None]] = {}
    for obj in vars(schemas).values():
        if not (isinstance(obj, type) and issubclass(obj, BaseModel)):
            continue
        for name, field in obj.model_fields.items():
            lo = hi = None
            for m in field.metadata:
                if isinstance(m, annotated_types.Ge):
                    lo = m.ge
                elif isinstance(m, annotated_types.Le):
                    hi = m.le
            if (lo is not None or hi is not None) and name not in out:
                out[name] = (lo, hi)
    return out


BOUNDS = _bounds()


def _num(x) -> str:
    return f"{x:g}" if isinstance(x, (int, float)) else str(x)


def _message(err: dict) -> tuple[str, str]:
    loc = [p for p in err.get("loc", ()) if p not in ("body", "query", "path")]
    field = next((str(p) for p in reversed(loc) if isinstance(p, str)), "")
    label = LABELS.get(field, field.replace("_", " ").capitalize() or "This form")
    kind, ctx = err.get("type", ""), err.get("ctx") or {}
    if kind in ("greater_than_equal", "less_than_equal", "greater_than", "less_than"):
        lo, hi = BOUNDS.get(field, (ctx.get("ge"), ctx.get("le")))
        if lo is not None and hi is not None:
            return field, f"{label} must be between {_num(lo)} and {_num(hi)}."
        if "ge" in ctx or "gt" in ctx:
            return field, f"{label} must be at least {_num(ctx.get('ge', ctx.get('gt')))}."
        return field, f"{label} must be at most {_num(ctx.get('le', ctx.get('lt')))}."
    if kind == "missing":
        return field, f"{label} is required."
    if kind == "string_too_short":
        return field, (f"{label} is required." if ctx.get("min_length") == 1
                       else f"{label} must be at least {ctx.get('min_length')} characters.")
    if kind == "string_too_long":
        return field, f"{label} is too long (at most {ctx.get('max_length')} characters)."
    if kind.startswith(("date", "datetime")):
        return field, f"{label} isn't a valid date."
    if kind == "int_from_float":
        return field, f"{label} must be a whole number."
    if kind.startswith(("int", "float", "decimal")):
        return field, f"{label} must be a number."
    if kind == "value_error" and isinstance(ctx.get("error"), schemas.FormError):
        return field, str(ctx["error"])  # already written for people
    if kind in ("value_error",) and "email" in err.get("msg", "").lower():
        return field, f"{label} isn't a valid email address."
    if kind == "literal_error" or kind == "enum":
        return field, f"{label} isn't one of the allowed choices."
    return field, f"{label}: {err.get('msg', 'is not valid')}."


async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = []
    for e in exc.errors():
        field, message = _message(e)
        errors.append({"field": field, "message": message})
    seen: list[str] = []
    for e in errors:
        if e["message"] not in seen:
            seen.append(e["message"])
    return JSONResponse(status_code=422, content={"detail": " ".join(seen) or "Please check the form.",
                                                  "errors": errors})
