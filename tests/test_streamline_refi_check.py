import contextlib
import copy
import io
import json
import os
import unittest
from fractions import Fraction
from typing import Any, Dict, List, Tuple

from streamline_refi_check.checks import evaluate
from streamline_refi_check.cli import main
from streamline_refi_check.model import InputError, Package, load_package
from streamline_refi_check.rules import fha_ntb, fmt, max_base, ntb, payment, recoup, seasoning

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def path(name: str) -> str:
    return os.path.join(ROOT, "samples", name)


def sample(name: str) -> Dict[str, Any]:
    with open(path(name), "rb") as fh:
        data: Dict[str, Any] = json.loads(fh.read().decode("utf-8"))
    return data


def build(o: Dict[str, Any]) -> Package:
    return load_package(json.dumps(o).encode("utf-8"))


def lines(o: Dict[str, Any]) -> List[str]:
    return [f.line("x") for f in evaluate(build(o))]


def has(out: List[str], text: str) -> bool:
    return any(text in x for x in out)


def with_new(o: Dict[str, Any], **kw: Any) -> Dict[str, Any]:
    c = copy.deepcopy(o)
    c["new_loan"].update(kw)
    return c


def with_old(o: Dict[str, Any], **kw: Any) -> Dict[str, Any]:
    c = copy.deepcopy(o)
    c["old_loan"].update(kw)
    return c


def months(o: Dict[str, Any]) -> str:
    m = recoup(build(o)).months
    return "none" if m is None else fmt(m)


def va_case(old_pi: str, base: str, rate: str, fees: List[Tuple[str, str]], **kw: Any) -> Dict[str, Any]:
    o = with_old(with_new(sample("clean_va.json"), base_amount=base, note_rate=rate, financed_funding_fee="0", **kw), pi_payment_current=old_pi)
    o["fees"] = [{"label": "fee %d" % i, "amount": a, "kind": k} for i, (a, k) in enumerate(fees)]
    return o


def run_cli(args: List[str]) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(args)
    return code, out.getvalue(), err.getvalue()


class StreamlineTests(unittest.TestCase):
    def test_fha_ntb_table_all_cells(self) -> None:
        table = {("fixed", "fixed"): -50, ("fixed", "one_year_arm"): -200, ("fixed", "hybrid_arm"): -200,
                 ("arm<15", "fixed"): 200, ("arm<15", "one_year_arm"): -100, ("arm<15", "hybrid_arm"): -100,
                 ("arm>=15", "fixed"): 200, ("arm>=15", "one_year_arm"): -200, ("arm>=15", "hybrid_arm"): -100}
        for (row, target), delta in table.items():
            self.assertTrue(fha_ntb(row, target, 0, 700, 700 + delta)[0], (row, target))
            self.assertFalse(fha_ntb(row, target, 35, 700, 700 + delta + 1)[0], (row, target))
        arm = with_old(sample("bad_fha.json"), type="arm", months_to_next_change=15)
        arm["new_loan"].update(type="one_year_arm", note_rate="4.55", term_months=300)
        self.assertFalse(ntb(build(arm)).ok)
        arm["new_loan"]["note_rate"] = "4.00"
        self.assertTrue(ntb(build(arm)).ok)
        early = with_old(arm, months_to_next_change=14)
        early["new_loan"]["note_rate"] = "5.00"
        self.assertTrue(ntb(build(early)).ok)
        self.assertTrue(fha_ntb("fixed", "fixed", 36, 700, 699)[0])
        self.assertFalse(fha_ntb("fixed", "fixed", 36, 700, 700)[0])
        self.assertFalse(fha_ntb("fixed", "hybrid_arm", 36, 700, 100)[0])
        self.assertTrue(has(["x " + fha_ntb("arm>=15", "one_year_arm", 40, 700, 100)[1]], "arm>=15 to one_year_arm is N/A"))

    def test_fha_term_reduction_50_dollar_cap(self) -> None:
        base = with_new(with_old(sample("bad_fha.json"), pi_payment_current="1288.37"), base_amount="200000", term_months=264)
        self.assertTrue(ntb(build(with_new(base, note_rate="5.75"))).ok)
        over = build(with_new(base, note_rate="5.90"))
        self.assertFalse(ntb(over).ok)
        self.assertTrue(has(ntb(over).notes, "increase at most 50"))
        shorter = build(with_new(base, note_rate="5.50", term_months=266))
        self.assertTrue(ntb(shorter).ok and not has(ntb(shorter).notes, "increase at most"))
        claimed = with_new(base, note_rate="5.90")
        claimed["stated"] = dict(claimed["stated"], ntb_pass=True)
        self.assertTrue(has(lines(claimed), "x ntb-rate error: ntb_pass: expected false, stated true"))

    def test_va_50bps_410_to_360_passes_in_integer_bps(self) -> None:
        o = with_new(with_old(sample("clean_va.json"), note_rate="4.10"), note_rate="3.60")
        self.assertTrue(ntb(build(o)).ok)
        self.assertTrue(has(ntb(build(o)).notes, "rate 4.10% to 3.60%, needs at least 50 bps lower"))
        self.assertFalse(ntb(build(with_new(o, note_rate="3.61"))).ok)
        arm = with_new(o, type="hybrid_arm", note_rate="2.10")
        self.assertTrue(ntb(build(arm)).ok)
        self.assertFalse(ntb(build(with_new(arm, note_rate="2.11"))).ok)
        self.assertTrue(ntb(build(with_old(arm, type="arm", months_to_next_change=3))).ok)
        points = with_new(arm, note_rate="2.00", discount_points_financed_pct="1.50", ltv="90.00")
        self.assertTrue(ntb(build(points)).ok)
        self.assertFalse(ntb(build(with_new(points, ltv="90.01"))).ok)
        self.assertTrue(ntb(build(with_new(points, discount_points_financed_pct="1.00", ltv="100.00"))).ok)
        self.assertFalse(ntb(build(with_new(points, discount_points_financed_pct="2.01", ltv="80.00"))).ok)
        self.assertTrue(has(lines(with_new(points, discount_points_financed_pct="2.01", ltv="80.00")), "x ntb-rate error: more than 2 financed discount points"))

    def test_va_seasoning_may1_to_nov27(self) -> None:
        o = with_new(with_old(sample("clean_va.json"), closing_date="2019-03-08", first_payment_due="2019-05-01"), note_date="2019-11-27")
        o["payments"] = [{"due_month": "2019-%02d" % m, "paid_on": "2019-%02d-03" % m, "amount_full": True} for m in range(5, 11)]
        self.assertTrue(seasoning(build(o))[0].ok)
        self.assertTrue(has(seasoning(build(o))[0].notes, "210 days from the first payment due 2019-05-01 (excluded) to the note date 2019-11-27 (included)"))
        self.assertFalse(seasoning(build(with_new(o, note_date="2019-11-26")))[0].ok)
        early = with_new(with_old(o, first_payment_due="2026-05-01"), note_date="2026-11-20")
        early["payments"] = [{"due_month": "2026-%02d" % m, "paid_on": "2026-%02d-03" % m, "amount_full": True} for m in range(5, 11)]
        early["payments"][0]["paid_on"] = "2026-04-20"
        self.assertEqual(seasoning(build(early))[1], True)
        claimed = dict(early, stated=dict(early["stated"], seasoned=True))
        self.assertTrue(has(lines(claimed), "x seasoning error: seasoned: expected false, stated true; the stated value anchors on the first payment made"))

    def test_va_late_payment_breaks_consecutive(self) -> None:
        o = copy.deepcopy(sample("clean_va.json"))
        for p in o["payments"]:
            if p["due_month"] in ("2026-07", "2026-08"):
                p["paid_on"] = "2026-09-02"
        result = seasoning(build(o))[0]
        self.assertFalse(result.ok)
        self.assertTrue(has(result.notes, "2 consecutive monthly payments"))
        self.assertTrue(has(lines(o), "x seasoning error: seasoned: expected false, stated true"))
        partial = copy.deepcopy(sample("clean_va.json"))
        partial["payments"][2]["amount_full"] = False
        self.assertFalse(seasoning(build(partial))[0].ok)
        with self.assertRaises(InputError):
            build(dict(o, payments=o["payments"] + [o["payments"][0]]))

    def test_fha_six_full_months_binds_over_210_days(self) -> None:
        o = sample("bad_fha.json")
        self.assertEqual((build(with_new(o, case_number_date="2026-10-04")).new.case_date - build(o).old.closing).days, 210)
        fail = seasoning(build(with_new(o, case_number_date="2026-10-31")))[0]
        self.assertFalse(fail.ok)
        self.assertTrue(has(fail.notes, "six full months after the first payment due 2026-05-01 end on 2026-11-01 (case number 2026-10-31)"))
        self.assertTrue(has(fail.notes, "237 days since closing 2026-03-08, need 210"))
        self.assertTrue(seasoning(build(with_new(o, case_number_date="2026-11-01")))[0].ok)
        late = with_old(with_new(o, case_number_date="2026-11-01"), first_payment_due="2026-03-31")
        self.assertTrue(has(seasoning(build(late))[0].notes, "assumption: the due day does not exist in the sixth month"))
        mod = with_old(with_new(o, case_number_date="2026-11-01"), modified_first_due="2026-07-01")
        self.assertFalse(seasoning(build(mod))[0].ok)

    def test_exhibit_b_example1_circular_pass_snprm_fail(self) -> None:
        o = sample("clean_va.json")
        self.assertEqual(payment(Fraction(608025), 400, 360), Fraction("2902.80"))
        self.assertNotEqual(payment(Fraction(608025), 400, 360), Fraction("2902.68"))
        self.assertEqual(months(o), "34.27")
        self.assertTrue(recoup(build(o)).ok)
        snprm = dict(o, rule_mode="snprm_2024")
        self.assertEqual(months(snprm), "36.90")
        self.assertFalse(recoup(build(snprm)).ok)
        out = lines(dict(snprm, stated=dict(o["stated"], recoup_months="36.90")))
        self.assertTrue(has(out, "x va-recoupment error: recoup_pass: expected false, stated true"))
        self.assertTrue(has(out, "recoupment 36.90 months over a P&I reduction of 187.98, limit 36, compared exactly"))
        tax = dict(o, fees=o["fees"] + [{"label": "Transfer tax", "amount": "10.00", "kind": "refi_caused_tax"}])
        self.assertEqual(months(tax), "34.27")
        self.assertEqual(months(dict(tax, rule_mode="snprm_2024")), "36.95")

    def test_exhibit_b_examples_reproduce(self) -> None:
        self.assertEqual(months(va_case("1266.71", "225000", "4.00", [("3436.49", "allowable")])), "17.85")
        self.assertEqual(months(va_case("939.55", "173000", "4.25", [("3436.49", "allowable"), ("1000.00", "lender_credit")])), "27.53")
        self.assertEqual(months(va_case("1073.64", "201000", "3.00", [("4436.49", "allowable")], type="hybrid_arm")), "19.61")
        eem = va_case("709.35", "129000", "4.00", [("2936.00", "allowable")], financed_eem="6000")
        self.assertEqual(months(eem), "31.41")
        self.assertEqual(months(dict(eem, rule_mode="snprm_2024")), "45.28")
        self.assertTrue(recoup(build(eem)).ok)
        self.assertFalse(recoup(build(dict(eem, rule_mode="snprm_2024"))).ok)
        same = va_case("1000.00", "300000", "4.00", [("0.01", "allowable")])
        self.assertTrue(has(recoup(build(with_new(same, note_rate="9.00"))).notes, "the new P&I is not lower"))
        self.assertFalse(recoup(build(with_new(same, note_rate="9.00"))).ok)

    def test_recoup_36_04_fails_not_rounded(self) -> None:
        o = va_case("1000.00", "324000", "0.00", [("3604.00", "allowable")])
        self.assertEqual(months(o), "36.04")
        self.assertFalse(recoup(build(o)).ok)
        self.assertTrue(recoup(build(o)).rounded_ok)
        o["stated"] = dict(o["stated"], recoup_months="36.0", recoup_pass=True)
        out = lines(o)
        self.assertTrue(has(out, "x va-recoupment error: recoup_pass: expected false, stated true; rounding the ratio before the 36-month test passes a loan that fails the exact test (36.04 months)"))
        self.assertTrue(has(out, "x va-recoupment error: recoup_months: expected 36.04, stated 36.0"))
        self.assertEqual(months(va_case("1000.00", "324000", "0.00", [("3600.00", "allowable")])), "36.00")
        self.assertTrue(recoup(build(va_case("1000.00", "324000", "0.00", [("3600.00", "allowable")]))).ok)

    def test_fha_max_base_with_refund_month_14(self) -> None:
        o = sample("bad_fha.json")
        got = max_base(build(o))
        self.assertEqual(got.maximum, 199760)
        self.assertTrue(has(got.notes, "less UFMIP refund 1890.00 (54% of 3500.00)"))
        self.assertFalse(got.ok)
        self.assertEqual(max_base(build(dict(o, ufmip_refund_month=1))).maximum, 201650 - Fraction(2800))
        self.assertEqual(max_base(build(dict(o, ufmip_refund_month=36))).maximum, 201650 - Fraction(350))
        none = {k: v for k, v in o.items() if k != "ufmip_refund_month"}
        self.assertEqual(max_base(build(none)).maximum, 201650)
        invest = with_new(o, occupancy="investment")
        self.assertEqual(max_base(build(invest)).maximum, 200000 - Fraction(1890))
        self.assertFalse(max_base(build(with_new(invest, type="one_year_arm"))).ok)
        self.assertEqual(max_base(build(with_old(o, original_principal_incl_ufmip="190000"))).maximum, 190000 - Fraction(1890))
        self.assertFalse(max_base(build(with_new(o, base_amount="199760", term_months=445))).ok)
        self.assertTrue(max_base(build(with_new(o, base_amount="199760", term_months=300))).ok)
        self.assertTrue(has(lines(o), "x fha-max-base warn: cash back 3350.00 is over 500"))
        with self.assertRaises(InputError):
            build(dict(o, ufmip_refund_month=37))

    def test_float_input_exit_2(self) -> None:
        code, out, err = run_cli([path("float.json")])
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "error: %s: a float literal is not allowed; use a decimal string" % path("float.json") + chr(10))
        self.assertEqual(run_cli(["--bogus"])[0], 2)
        with self.assertRaises(InputError):
            build(dict(sample("clean_va.json"), rule_mode="snprm"))
        with self.assertRaises(InputError):
            build(dict(sample("bad_fha.json"), rule_mode="snprm_2024"))

    def test_cli_clean_sample_exit_0(self) -> None:
        code, out, err = run_cli([path("clean_va.json")])
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("files: 1, errors: 0, warnings: 0" + chr(10)))

    def test_cli_bad_sample_exit_1(self) -> None:
        code, out, err = run_cli([path("bad_fha.json")])
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.endswith("files: 1, errors: 4, warnings: 1" + chr(10)))


if __name__ == "__main__":
    unittest.main()
