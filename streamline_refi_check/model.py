import json
import string
from datetime import date
from fractions import Fraction
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

MAX_BYTES = 1000000
PROGRAMS = ("fha", "va")
MODES = ("circular_26_19_22", "snprm_2024")
OLD_TYPES = ("fixed", "arm")
NEW_TYPES = ("fixed", "one_year_arm", "hybrid_arm")
OCCUPANCIES = ("primary", "secondary", "investment")
FEE_KINDS = ("allowable", "credit_report", "appraisal", "discount_points", "funding_fee", "per_diem_interest", "escrow", "prepaid_tax", "prepaid_insurance",
             "special_assessment", "hoa", "refi_caused_tax", "lender_credit")
ID_CHARS = string.ascii_letters + string.digits + "_-. "
DIGITS = string.digits


class InputError(Exception):
    pass


class Finding(NamedTuple):
    check: str
    severity: str
    message: str

    def line(self, name: str) -> str:
        return "%s %s %s: %s" % (name, self.check, self.severity, self.message)


class Payment(NamedTuple):
    due: int          # year * 12 + month - 1
    paid_on: date
    full: bool


class Fee(NamedTuple):
    label: str
    amount: Fraction
    kind: str


class Old(NamedTuple):
    closing: date
    first_due: date
    original: Fraction
    upb: Fraction
    interest: Fraction
    late: Fraction
    shortage: Fraction
    mip_due: Fraction
    rate: int
    mip_bps: int
    kind: str
    months_to_change: Optional[int]
    remaining: int
    pi: Fraction
    ufmip_paid: Fraction
    modified: Optional[date]
    assumed: Optional[date]


class New(NamedTuple):
    case_date: Optional[date]
    note_date: date
    first_due: date
    base: Fraction
    rate: int
    mip_bps: int
    kind: str
    term: int
    funding_fee: Fraction
    eem: Fraction
    points_bps: int
    ltv_bps: Optional[int]
    occupancy: str


class Stated(NamedTuple):
    seasoned: bool
    ntb: bool
    recoup_months: Optional[str]
    recoup_pass: Optional[bool]
    max_base: Optional[Fraction]
    verdict: bool


class Package(NamedTuple):
    program: str
    mode: str
    old: Old
    payments: List[Payment]
    new: New
    fees: List[Fee]
    refund_month: Optional[int]
    stated: Stated


def _no_float(text: str) -> Any:
    raise InputError("a float literal is not allowed; use a decimal string")


def _no_const(text: str) -> Any:
    raise InputError("invalid JSON constant " + text)


def parse_bytes(data: bytes) -> Any:
    if len(data) > MAX_BYTES:
        raise InputError("file is larger than 1000000 bytes")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")
    try:
        return json.loads(text, parse_float=_no_float, parse_constant=_no_const)
    except ValueError:
        raise InputError("invalid JSON")
    except RecursionError:
        raise InputError("invalid JSON")


def keys(obj: Any, names: List[str], where: str, optional: Optional[List[str]] = None) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        raise InputError(where + " must be an object")
    allowed = set(names) | set(optional or [])
    for k in obj:
        if k not in allowed:
            raise InputError(where + ": unknown key " + str(k))
    for k in names:
        if k not in obj:
            raise InputError(where + ": missing key " + k)
    return obj


def decimal(v: Any, where: str, whole_max: int, places: int) -> Tuple[int, str]:
    if not isinstance(v, str) or not v:
        raise InputError(where + " must be a decimal string")
    whole, dot, frac = v.partition(".")
    if not 1 <= len(whole) <= whole_max or not all(c in DIGITS for c in whole) or (dot and not 1 <= len(frac) <= places) or not all(c in DIGITS for c in frac):
        raise InputError("%s must be a decimal string with at most %d decimals" % (where, places))
    return int(whole), frac


def money(v: Any, where: str) -> Fraction:
    decimal(v, where, 12, 2)
    return Fraction(v)


def bps(v: Any, where: str) -> int:
    """A percentage written as a decimal string with at most 2 decimals, as whole basis points."""
    whole, frac = decimal(v, where, 3, 2)
    return whole * 100 + int((frac + "00")[:2])


def count(v: Any, where: str, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise InputError("%s must be a whole number from %d to %d" % (where, low, high))
    return v


def flag(v: Any, where: str) -> bool:
    if not isinstance(v, bool):
        raise InputError(where + " must be true or false")
    return v


def choice(v: Any, options: Tuple[str, ...], where: str) -> str:
    if not isinstance(v, str) or v not in options:
        raise InputError(where + " must be one of " + ", ".join(options))
    return v


def when(v: Any, where: str) -> date:
    ok = isinstance(v, str) and len(v) == 10 and v[4] == "-" and v[7] == "-" and all(c in DIGITS for c in v[:4] + v[5:7] + v[8:])
    if not ok:
        raise InputError(where + " must be a date written YYYY-MM-DD")
    try:
        return date(int(v[:4]), int(v[5:7]), int(v[8:]))
    except ValueError:
        raise InputError(where + " is not a real date")


def month_index(v: Any, where: str) -> int:
    ok = isinstance(v, str) and len(v) == 7 and v[4] == "-" and all(c in DIGITS for c in v[:4] + v[5:])
    if not ok or not 1 <= int(v[5:]) <= 12 or int(v[:4]) < 1900:
        raise InputError(where + " must be a month written YYYY-MM")
    return int(v[:4]) * 12 + int(v[5:]) - 1


def load_old(raw: Any) -> Old:
    names = ["closing_date", "first_payment_due", "original_principal_incl_ufmip", "upb_month_prior", "interest_due", "late_charges", "escrow_shortage", "mip_due",
             "note_rate", "annual_mip_bps", "type", "remaining_term_months", "pi_payment_current"]
    o = keys(raw, names, "old_loan", ["months_to_next_change", "ufmip_paid", "modified_first_due", "assumed_on"])
    kind = choice(o["type"], OLD_TYPES, "old_loan.type")
    change = count(o["months_to_next_change"], "old_loan.months_to_next_change", 0, 600) if "months_to_next_change" in o else None
    if kind == "arm" and change is None:
        raise InputError("old_loan.months_to_next_change is needed for an arm")
    m = {k: money(o[k], "old_loan." + k) for k in ["original_principal_incl_ufmip", "upb_month_prior", "interest_due", "late_charges", "escrow_shortage", "mip_due", "pi_payment_current"]}
    return Old(when(o["closing_date"], "old_loan.closing_date"), when(o["first_payment_due"], "old_loan.first_payment_due"), m["original_principal_incl_ufmip"], m["upb_month_prior"],
               m["interest_due"], m["late_charges"], m["escrow_shortage"], m["mip_due"], bps(o["note_rate"], "old_loan.note_rate"), count(o["annual_mip_bps"], "old_loan.annual_mip_bps", 0, 1000),
               kind, change, count(o["remaining_term_months"], "old_loan.remaining_term_months", 1, 600), m["pi_payment_current"],
               money(o["ufmip_paid"], "old_loan.ufmip_paid") if "ufmip_paid" in o else Fraction(0),
               when(o["modified_first_due"], "old_loan.modified_first_due") if "modified_first_due" in o else None,
               when(o["assumed_on"], "old_loan.assumed_on") if "assumed_on" in o else None)


def load_new(raw: Any, program: str) -> New:
    n = keys(raw, ["note_date", "first_payment_due", "base_amount", "note_rate", "type", "term_months", "occupancy"], "new_loan",
             ["case_number_date", "annual_mip_bps", "financed_funding_fee", "financed_eem", "discount_points_financed_pct", "ltv"])
    case = when(n["case_number_date"], "new_loan.case_number_date") if "case_number_date" in n else None
    if program == "fha" and case is None:
        raise InputError("new_loan.case_number_date is needed for fha")
    return New(case, when(n["note_date"], "new_loan.note_date"), when(n["first_payment_due"], "new_loan.first_payment_due"), money(n["base_amount"], "new_loan.base_amount"),
               bps(n["note_rate"], "new_loan.note_rate"), count(n.get("annual_mip_bps", 0), "new_loan.annual_mip_bps", 0, 1000), choice(n["type"], NEW_TYPES, "new_loan.type"),
               count(n["term_months"], "new_loan.term_months", 1, 600), money(n.get("financed_funding_fee", "0"), "new_loan.financed_funding_fee"),
               money(n.get("financed_eem", "0"), "new_loan.financed_eem"), bps(n.get("discount_points_financed_pct", "0"), "new_loan.discount_points_financed_pct"),
               bps(n["ltv"], "new_loan.ltv") if "ltv" in n else None, choice(n["occupancy"], OCCUPANCIES, "new_loan.occupancy"))


def load_package(data: bytes) -> Package:
    r = keys(parse_bytes(data), ["program", "old_loan", "payments", "new_loan", "fees", "stated"], "package", ["rule_mode", "ufmip_refund_month"])
    program = choice(r["program"], PROGRAMS, "program")
    if "rule_mode" in r and program != "va":
        raise InputError("rule_mode is only for va")
    mode = choice(r.get("rule_mode", MODES[0]), MODES, "rule_mode")
    pays, fees_raw = r["payments"], r["fees"]
    if not isinstance(pays, list) or not isinstance(fees_raw, list) or len(pays) > 120 or len(fees_raw) > 100:
        raise InputError("payments and fees must be lists of at most 120 and 100 items")
    payments = []
    for i, p in enumerate(pays):
        w = "payments[%d]" % i
        d = keys(p, ["due_month", "paid_on", "amount_full"], w)
        payments.append(Payment(month_index(d["due_month"], w + ".due_month"), when(d["paid_on"], w + ".paid_on"), flag(d["amount_full"], w + ".amount_full")))
    if len(set(p.due for p in payments)) != len(payments):
        raise InputError("payments must not repeat a due month")
    fees = []
    for i, f in enumerate(fees_raw):
        w = "fees[%d]" % i
        d = keys(f, ["label", "amount", "kind"], w)
        if not isinstance(d["label"], str) or not 1 <= len(d["label"]) <= 40 or not all(c in ID_CHARS for c in d["label"]):
            raise InputError(w + ".label must be 1 to 40 letters, digits, spaces, dots, dashes or underscores")
        fees.append(Fee(d["label"], money(d["amount"], w + ".amount"), choice(d["kind"], FEE_KINDS, w + ".kind")))
    old, new = load_old(r["old_loan"]), load_new(r["new_loan"], program)
    refund = count(r["ufmip_refund_month"], "ufmip_refund_month", 1, 36) if "ufmip_refund_month" in r else None
    s = keys(r["stated"], ["seasoned", "ntb_pass", "verdict"], "stated", ["recoup_months", "recoup_pass", "max_base_amount"])
    if program == "fha" and ("recoup_months" in s or "recoup_pass" in s) or program == "va" and "max_base_amount" in s:
        raise InputError("stated has a field that does not belong to the program")
    months = s.get("recoup_months")
    if months is not None:
        decimal(months, "stated.recoup_months", 6, 4)
    stated = Stated(flag(s["seasoned"], "stated.seasoned"), flag(s["ntb_pass"], "stated.ntb_pass"), months, flag(s["recoup_pass"], "stated.recoup_pass") if "recoup_pass" in s else None,
                    money(s["max_base_amount"], "stated.max_base_amount") if "max_base_amount" in s else None, flag(s["verdict"], "stated.verdict"))
    return Package(program, mode, old, payments, new, fees, refund, stated)
