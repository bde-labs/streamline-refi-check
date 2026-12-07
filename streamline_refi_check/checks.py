from fractions import Fraction
from typing import List

from .model import Finding, Package
from .rules import RECOUP_LIMIT, fmt, max_base, ntb, recoup, seasoning

SE, NT, VR, FM, VD = "seasoning", "ntb-rate", "va-recoupment", "fha-max-base", "verdict"


def word(b: bool) -> str:
    return "true" if b else "false"


def evaluate(p: Package) -> List[Finding]:
    s = p.stated
    out: List[Finding] = []
    season, alt = seasoning(p)
    out += [Finding(SE, "info", x) for x in season.notes]
    if s.seasoned != season.ok:
        if alt is not None and s.seasoned == alt:
            out.append(Finding(SE, "error", "seasoned: expected %s, stated %s; the stated value anchors on the first payment made (the 38 CFR 36.4306 wording before 2019), the statute uses the first payment due date" % (word(season.ok), word(s.seasoned))))
        else:
            out.append(Finding(SE, "error", "seasoned: expected %s, stated %s" % (word(season.ok), word(s.seasoned))))
    rate = ntb(p)
    out += [Finding(NT, "info", x) for x in rate.notes]
    if p.program == "va" and p.new.points_bps > 200 and p.old.kind == "fixed" and p.new.kind != "fixed":
        out.append(Finding(NT, "error", "more than 2 financed discount points"))
    if s.ntb != rate.ok:
        why = " (a cell marked N/A cannot be eligible)" if any("N/A" in x for x in rate.notes) else ""
        out.append(Finding(NT, "error", "ntb_pass: expected %s, stated %s%s" % (word(rate.ok), word(s.ntb), why)))
    third = True
    if p.program == "va":
        rc = recoup(p)
        third = rc.ok
        out += [Finding(VR, "info", x) for x in rc.notes]
        shown = fmt(rc.months) if rc.months is not None else None
        if s.recoup_pass is not None and s.recoup_pass != rc.ok:
            if s.recoup_pass and not rc.ok and rc.rounded_ok:
                out.append(Finding(VR, "error", "recoup_pass: expected false, stated true; rounding the ratio before the %d-month test passes a loan that fails the exact test (%s months)" % (RECOUP_LIMIT, shown)))
            else:
                out.append(Finding(VR, "error", "recoup_pass: expected %s, stated %s" % (word(rc.ok), word(s.recoup_pass))))
        if s.recoup_months is not None and s.recoup_months != shown:
            out.append(Finding(VR, "error", "recoup_months: expected %s, stated %s" % (shown, s.recoup_months)))
    else:
        mb = max_base(p)
        third = mb.ok
        out += [Finding(FM, "info", x) for x in mb.notes]
        if mb.warn:
            out.append(Finding(FM, "warn", mb.warn))
        if p.new.base > mb.maximum:
            out.append(Finding(FM, "error", "base amount %s is above the maximum %s" % (fmt(p.new.base), fmt(mb.maximum))))
        if s.max_base is not None and s.max_base != mb.maximum:
            out.append(Finding(FM, "error", "max_base_amount: expected %s, stated %s" % (fmt(mb.maximum), fmt(s.max_base))))
    verdict = season.ok and rate.ok and third
    out.append(Finding(VD, "info", "%s streamline is %s" % (p.program, "eligible" if verdict else "not eligible")))
    if s.verdict != verdict:
        out.append(Finding(VD, "error", "verdict: expected %s, stated %s" % (word(verdict), word(s.verdict))))
    return out
