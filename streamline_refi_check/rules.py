"""Streamline refinance rules. Sources: HUD Handbook 4000.1 Update 18 II.A.8.d; 38 U.S.C. 3709; VA Circular 26-19-22 with Exhibits A to C; the 2024 supplemental
proposed rule (FR Doc. 2024-04884) as an optional mode. All rates are whole basis points and all ratios are exact fractions."""
from calendar import monthrange
from datetime import date
from fractions import Fraction
from typing import Dict, List, NamedTuple, Optional, Tuple

from .model import Package

SEASON_DAYS = 210
SEASON_PAYMENTS = 6
RECOUP_LIMIT = 36
FHA_PAYMENT_CAP = 50
CASH_BACK_WARN = 500
INCLUDED = ("allowable", "credit_report", "appraisal", "discount_points")
# (row, target): the new combined rate may be at most old combined + delta basis points; None means N/A
TABLE_SHORT: Dict[Tuple[str, str], int] = {("fixed", "fixed"): -50, ("fixed", "one_year_arm"): -200, ("fixed", "hybrid_arm"): -200,
                                           ("arm<15", "fixed"): 200, ("arm<15", "one_year_arm"): -100, ("arm<15", "hybrid_arm"): -100,
                                           ("arm>=15", "fixed"): 200, ("arm>=15", "one_year_arm"): -200, ("arm>=15", "hybrid_arm"): -100}
TABLE_LONG: Dict[Tuple[str, str], Optional[int]] = {("fixed", "fixed"): -1, ("arm<15", "fixed"): 200, ("arm>=15", "fixed"): 200}


class Result(NamedTuple):
    ok: bool
    notes: List[str]


def cents(x: Fraction) -> Fraction:
    return Fraction((x * 100 + Fraction(1, 2)).__floor__(), 100)


def payment(principal: Fraction, rate_bps: int, term: int) -> Fraction:
    if rate_bps == 0:
        return cents(principal / term)
    r = Fraction(rate_bps, 120000)
    return cents(principal * r / (1 - (1 + r) ** -term))


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, min(d.day, monthrange(y, m + 1)[1]))


def fmt(x: Fraction) -> str:
    c = cents(x) * 100
    return "%d.%02d" % (c.numerator // 100, c.numerator % 100)


def pct(b: int) -> str:
    return "%d.%02d%%" % (b // 100, b % 100)


def cut_index(p: Package) -> Optional[int]:
    d = [x for x in (p.old.modified, p.old.assumed) if x is not None]
    return max(x.year * 12 + x.month - 1 for x in d) if d else None


def longest_run(dues: List[int]) -> int:
    best = run = 0
    prev = -10
    for d in sorted(dues):
        run = run + 1 if d == prev + 1 else 1
        best, prev = max(best, run), d
    return best


def seasoning(p: Package) -> Tuple[Result, Optional[bool]]:
    """The seasoning result and the result of the pre-2019 'first payment made' anchor (VA only)."""
    o, n = p.old, p.new
    cut = cut_index(p) if p.program == "fha" or p.mode == "snprm_2024" else None
    if p.program == "fha":
        case = n.case_date or n.note_date
        counted = [x for x in p.payments if x.full and x.paid_on <= case and (cut is None or x.due >= cut)]
        six = add_months(o.first_due, 6)
        days = (case - o.closing).days
        notes = ["%d payments counted, need %d" % (len(counted), SEASON_PAYMENTS), "six full months after the first payment due %s end on %s (case number %s)" % (o.first_due.isoformat(), six.isoformat(), case.isoformat()),
                 "%d days since closing %s, need %d" % (days, o.closing.isoformat(), SEASON_DAYS)]
        if o.first_due.day > monthrange(six.year, six.month)[1]:
            notes.append("assumption: the due day does not exist in the sixth month, so the end of that month is used")
        return Result(len(counted) >= SEASON_PAYMENTS and six <= case and days >= SEASON_DAYS, notes), None
    anchor = o.first_due
    later = [x for x in (o.modified, o.assumed) if x is not None]
    if p.mode == "snprm_2024" and later:
        anchor = max(later)
    timely = [x.due for x in p.payments if x.full and x.paid_on <= n.note_date and x.paid_on.year * 12 + x.paid_on.month - 1 <= x.due and (cut is None or x.due >= cut)]
    run = longest_run(timely)
    days = (n.note_date - anchor).days
    made = sorted(x.paid_on for x in p.payments if x.full and x.paid_on <= n.note_date)
    alt = len(made) >= SEASON_PAYMENTS and (n.note_date - made[0]).days >= SEASON_DAYS
    notes = ["%d consecutive monthly payments made in or before their due month, need %d" % (run, SEASON_PAYMENTS),
             "%d days from the first payment due %s (excluded) to the note date %s (included), need %d" % (days, anchor.isoformat(), n.note_date.isoformat(), SEASON_DAYS)]
    return Result(run >= SEASON_PAYMENTS and days >= SEASON_DAYS, notes), alt


def row_of(p: Package) -> str:
    o = p.old
    return "fixed" if o.kind == "fixed" else ("arm<15" if (o.months_to_change or 0) < 15 else "arm>=15")


def mip_month(balance: Fraction, bps: int) -> Fraction:
    return cents(balance * bps / 120000)


def fha_ntb(row: str, target: str, reduction: int, old_c: int, new_c: int) -> Tuple[bool, str]:
    long_table = reduction >= 36
    delta = (TABLE_LONG if long_table else TABLE_SHORT).get((row, target))
    where = "term reduction of %d months (3 years or more table)" % reduction if long_table else "term reduction of %d months (under 3 years table)" % reduction
    if delta is None:
        return False, "%s: %s to %s is N/A" % (where, row, target)
    word = "below the prior combined rate" if delta == -1 else "at most %d bps %s the prior combined rate" % (abs(delta), "above" if delta > 0 else "below")
    ok = new_c <= old_c + delta
    return ok, "%s: %s to %s, combined %s to %s, needs %s" % (where, row, target, pct(old_c), pct(new_c), word)


def ntb(p: Package) -> Result:
    o, n = p.old, p.new
    if p.program == "fha":
        old_c, new_c = o.rate + o.mip_bps, n.rate + n.mip_bps
        reduction = o.remaining - n.term
        ok, note = fha_ntb(row_of(p), n.kind, reduction, old_c, new_c)
        notes = [note]
        if reduction >= 36 and ok:
            old_pay, new_pay = o.pi + mip_month(o.upb, o.mip_bps), payment(n.base, n.rate, n.term) + mip_month(n.base, n.mip_bps)
            cap_ok = new_pay - old_pay <= FHA_PAYMENT_CAP
            notes.append("principal, interest and MIP payment %s against %s, increase at most %d" % (fmt(new_pay), fmt(old_pay), FHA_PAYMENT_CAP))
            ok = cap_ok
        return Result(ok, notes)
    if o.kind == "arm":
        return Result(True, ["the loan being refinanced is an ARM: the rate test is exempt"])
    need = 50 if n.kind == "fixed" else 200
    ok = n.rate <= o.rate - need
    notes = ["fixed to %s, rate %s to %s, needs at least %d bps lower" % (n.kind, pct(o.rate), pct(n.rate), need)]
    if n.kind != "fixed" and n.points_bps > 0:
        limit = 9000 if n.points_bps > 100 else 10000
        pts_ok = n.points_bps <= 200 and n.ltv_bps is not None and n.ltv_bps <= limit
        notes.append("financed discount points %s need LTV at most %s (LTV %s)" % (pct(n.points_bps), pct(limit), "missing" if n.ltv_bps is None else pct(n.ltv_bps)))
        if n.points_bps > 200:
            notes.append("more than 2 financed points")
        ok = ok and pts_ok
    return Result(ok, notes)


class Recoup(NamedTuple):
    ok: bool
    months: Optional[Fraction]
    notes: List[str]
    rounded_ok: bool


def recoup(p: Package) -> Recoup:
    o, n, snprm = p.old, p.new, p.mode == "snprm_2024"
    kinds = INCLUDED + (("refi_caused_tax",) if snprm else ())
    credits = sum((f.amount for f in p.fees if f.kind == "lender_credit"), Fraction(0))
    num = sum((f.amount for f in p.fees if f.kind in kinds), Fraction(0)) - credits
    new_pi = payment(n.base + (n.funding_fee + n.eem if snprm else Fraction(0)), n.rate, n.term)
    denom = o.pi - new_pi
    notes = ["included fees less lender credits %s, old P&I %s, new P&I %s%s" % (fmt(num), fmt(o.pi), fmt(new_pi), " (financed funding fee and EEM kept)" if snprm else " (financed funding fee and EEM left out)")]
    months: Optional[Fraction] = None
    if denom <= 0:
        ok = num <= 0
        notes.append("the new P&I is not lower: no fees, closing costs or expenses may be incurred" + ("" if ok else " (included fees %s)" % fmt(num)))
    else:
        months = num / denom if num > 0 else Fraction(0)
        ok = months <= RECOUP_LIMIT
        notes.append("recoupment %s months over a P&I reduction of %s, limit %d, compared exactly" % (fmt(months), fmt(denom), RECOUP_LIMIT))
    one = months is not None and (months * 10 + Fraction(1, 2)).__floor__() <= RECOUP_LIMIT * 10
    cnum = num + sum((f.amount for f in p.fees if f.kind == "funding_fee" or (f.kind == "refi_caused_tax" and not snprm)), Fraction(0))
    cden = o.pi - payment(n.base + n.funding_fee + n.eem, n.rate, n.term)
    notes.append("comparison statement (funding fee included): %s" % (fmt(cnum / cden) + " months" if cden > 0 and cnum > 0 else "no recoupment period"))
    return Recoup(ok, months, notes, ok or one)


class MaxBase(NamedTuple):
    ok: bool
    maximum: Fraction
    notes: List[str]
    warn: Optional[str]


def max_base(p: Package) -> MaxBase:
    o, n = p.old, p.new
    invest = n.occupancy == "investment"
    payoff = o.upb + (Fraction(0) if invest else o.interest + o.late + o.shortage + o.mip_due)
    pct_back = 80 - 2 * (p.refund_month - 1) if p.refund_month else 0
    refund = o.ufmip_paid * pct_back / 100
    top = min(payoff, o.original) - refund
    term_max = min(o.remaining + 144, 360)
    ok = n.base <= top and n.term <= term_max and (not invest or n.kind == "fixed")
    notes = ["maximum base amount %s = lesser of %s and %s, less UFMIP refund %s (%d%% of %s)" % (fmt(top), fmt(payoff), fmt(o.original), fmt(refund), pct_back, fmt(o.ufmip_paid)),
             "base amount %s, term %d months against a maximum of %d" % (fmt(n.base), n.term, term_max)]
    if invest and n.kind != "fixed":
        notes.append("an investment property may only streamline into a fixed rate")
    back = max(Fraction(0), n.base - payoff)
    return MaxBase(ok, top, notes, "cash back %s is over %d" % (fmt(back), CASH_BACK_WARN) if back > CASH_BACK_WARN else None)
