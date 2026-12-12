"""Worked GST examples. Every expected figure was calculated by hand (see comments)."""
from decimal import Decimal as D

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from . import engine, gstin, states, words
from .engine import LineIn, TaxError, compute


def line(qty, rate, gst=18, pct=0, amt=0):
    return LineIn(qty=D(str(qty)), rate=D(str(rate)), gst_rate=D(str(gst)), discount_pct=D(str(pct)), discount_amount=D(str(amt)))


def valid_gstin(prefix14):
    return prefix14 + gstin.check_digit(prefix14)


class WorkedExamples(SimpleTestCase):
    def check(self, result, taxable, cgst, sgst, igst, total, round_off="0.00"):
        self.assertEqual(result.taxable, D(taxable), "taxable")
        self.assertEqual(result.cgst, D(cgst), "cgst")
        self.assertEqual(result.sgst, D(sgst), "sgst")
        self.assertEqual(result.igst, D(igst), "igst")
        self.assertEqual(result.total, D(total), "total")
        self.assertEqual(result.round_off, D(round_off), "round off")
        self.assertEqual(result.total, result.taxable + result.tax + result.round_off)

    # 1. Intra-state 1 x 1000 @18: CGST 9% = 90, SGST 9% = 90
    def test_01_intra_state_basic(self):
        self.check(compute([line(1, 1000)], interstate=False), "1000.00", "90.00", "90.00", "0.00", "1180.00")

    # 2. Inter-state 1 x 1000 @18: IGST 180
    def test_02_inter_state_basic(self):
        self.check(compute([line(1, 1000)], interstate=True), "1000.00", "0.00", "0.00", "180.00", "1180.00")

    # 3. 3 x 850 = 2550; 9% = 229.50 each
    def test_03_quantity(self):
        self.check(compute([line(3, 850)], interstate=False), "2550.00", "229.50", "229.50", "0.00", "3009.00")

    # 4. 999.99 x 9% = 89.9991 -> 90.00 each; 1179.99 rounds up to 1180 (+0.01)
    def test_04_round_off_up_intra(self):
        self.check(compute([line(1, "999.99")], interstate=False), "999.99", "90.00", "90.00", "0.00", "1180.00", "0.01")

    # 5. 999.99 x 18% = 179.9982 -> 180.00; 1179.99 -> 1180 (+0.01)
    def test_05_round_off_up_inter(self):
        self.check(compute([line(1, "999.99")], interstate=True), "999.99", "0.00", "0.00", "180.00", "1180.00", "0.01")

    # 6. 100.40 x 9% = 9.036 -> 9.04 each; 118.48 -> 118 (-0.48)
    def test_06_round_off_down(self):
        self.check(compute([line(1, "100.40")], interstate=False), "100.40", "9.04", "9.04", "0.00", "118.00", "-0.48")

    # 7. 0% line of 10.50: exactly half a rupee rounds up to 11 (+0.50)
    def test_07_half_rupee_rounds_up(self):
        self.check(compute([line(1, "10.50", gst=0)], interstate=False), "10.50", "0.00", "0.00", "0.00", "11.00", "0.50")

    # 8. 2 x 500 = 1000, 10% discount = 100 -> 900; 9% = 81 each
    def test_08_line_discount_percent(self):
        result = compute([line(2, 500, pct=10)], interstate=False)
        self.check(result, "900.00", "81.00", "81.00", "0.00", "1062.00")
        self.assertEqual(result.line_discount, D("100.00"))

    # 9. 1000 - Rs150 = 850; 9% = 76.50 each
    def test_09_line_discount_rupees(self):
        self.check(compute([line(1, 1000, amt=150)], interstate=False), "850.00", "76.50", "76.50", "0.00", "1003.00")

    # 10. 10% (100) then Rs50 = 150 off -> 850
    def test_10_percent_and_rupee_discount(self):
        self.check(compute([line(1, 1000, pct=10, amt=50)], interstate=False), "850.00", "76.50", "76.50", "0.00", "1003.00")

    # 11. Bill discount 100 over 1000 and 500 -> 66.67 / 33.33; taxes 84.00 + 42.00 per head
    def test_11_bill_discount_apportioned_before_tax(self):
        result = compute([line(1, 1000), line(1, 500)], interstate=False, bill_discount=100)
        self.assertEqual([l.bill_discount for l in result.lines], [D("66.67"), D("33.33")])
        self.assertEqual([l.taxable for l in result.lines], [D("933.33"), D("466.67")])
        self.check(result, "1400.00", "126.00", "126.00", "0.00", "1652.00")

    # 12. Bill discount 200 over 1000 @18 and 1000 @12 -> 100 each: 900 x 9% = 81, 900 x 6% = 54
    def test_12_bill_discount_mixed_rates(self):
        result = compute([line(1, 1000), line(1, 1000, gst=12)], interstate=False, bill_discount=200)
        self.check(result, "1800.00", "135.00", "135.00", "0.00", "2070.00")

    # 13. Bill discount 100 over three lines of 100: 33.34 + 33.33 + 33.33 = 100 exactly
    def test_13_bill_discount_remainder_paisa(self):
        result = compute([line(1, 100), line(1, 100), line(1, 100)], interstate=False, bill_discount=100)
        shares = [l.bill_discount for l in result.lines]
        self.assertEqual(sum(shares), D("100.00"))
        self.assertEqual(sorted(shares), [D("33.33"), D("33.33"), D("33.34")])

    # 14. Inclusive 1180 @18: taxable 1180 / 1.18 = 1000
    def test_14_inclusive_intra(self):
        self.check(compute([line(1, 1180)], interstate=False, inclusive=True), "1000.00", "90.00", "90.00", "0.00", "1180.00")

    # 15. Inclusive 1000 @18: 847.4576 -> 847.46; 9% = 76.2714 -> 76.27 each; 1000.00
    def test_15_inclusive_odd_amount(self):
        self.check(compute([line(1, 1000)], interstate=False, inclusive=True), "847.46", "76.27", "76.27", "0.00", "1000.00")

    # 16. Inclusive inter 1000 @18: 847.46 x 18% = 152.5428 -> 152.54
    def test_16_inclusive_inter(self):
        self.check(compute([line(1, 1000)], interstate=True, inclusive=True), "847.46", "0.00", "0.00", "152.54", "1000.00")

    # 17. Inclusive 105 @5: 100 + 2.50 + 2.50
    def test_17_inclusive_five_percent(self):
        self.check(compute([line(1, 105, gst=5)], interstate=False, inclusive=True), "100.00", "2.50", "2.50", "0.00", "105.00")

    # 18. Inclusive 500 @12: 446.4286 -> 446.43; 6% = 26.7858 -> 26.79 each; 500.01 -> 500 (-0.01)
    def test_18_inclusive_rounding_back(self):
        self.check(compute([line(1, 500, gst=12)], interstate=False, inclusive=True), "446.43", "26.79", "26.79", "0.00", "500.00", "-0.01")

    # 19. 1000 each at 18, 12, 5 and 0: tax 90+60+25+0 per head -> 4350
    def test_19_multiple_rates(self):
        result = compute([line(1, 1000), line(1, 1000, gst=12), line(1, 1000, gst=5), line(1, 1000, gst=0)], interstate=False)
        self.check(result, "4000.00", "175.00", "175.00", "0.00", "4350.00")

    # 20. Tax table groups by rate
    def test_20_rate_summary(self):
        result = compute([line(1, 1000), line(1, 500), line(1, 1000, gst=12)], interstate=True)
        self.assertEqual(result.rate_summary(), [
            (D("12"), D("1000.00"), D("0.00"), D("0.00"), D("120.00")),
            (D("18"), D("1500.00"), D("0.00"), D("0.00"), D("270.00")),
        ])

    # 21. Nil-rated inter-state line: no IGST
    def test_21_zero_rate_inter(self):
        self.check(compute([line(2, 250, gst=0)], interstate=True), "500.00", "0.00", "0.00", "0.00", "500.00")

    # 22. Bill of supply (composition / unregistered): no tax at all
    def test_22_bill_of_supply(self):
        self.check(compute([line(1, "1000.40")], interstate=False, tax_applicable=False), "1000.40", "0.00", "0.00", "0.00", "1000.00", "-0.40")

    # 23. Fractional quantity 2.5 x 400 = 1000
    def test_23_fractional_quantity(self):
        self.check(compute([line("2.5", 400)], interstate=False), "1000.00", "90.00", "90.00", "0.00", "1180.00")

    # 24. 3 x 333.333 = 999.999 -> 1000.00
    def test_24_line_value_rounded_to_paisa(self):
        self.check(compute([line(3, "333.333")], interstate=False), "1000.00", "90.00", "90.00", "0.00", "1180.00")

    # 25. 28% inter-state
    def test_25_twenty_eight_percent(self):
        self.check(compute([line(1, 1000, gst=28)], interstate=True), "1000.00", "0.00", "0.00", "280.00", "1280.00")

    # 26. 7 x 13.13 = 91.91; 9% = 8.2719 -> 8.27 each; 108.45 -> 108 (-0.45)
    def test_26_paise_level(self):
        self.check(compute([line(7, "13.13")], interstate=False), "91.91", "8.27", "8.27", "0.00", "108.00", "-0.45")

    # 27. Tax rounded per line, not on the total: three 0.05 lines have 0.0045 CGST each -> 0.00
    def test_27_round_per_line(self):
        result = compute([line(1, "0.05")] * 3, interstate=False)
        self.assertEqual(result.cgst, D("0.00"))
        self.assertEqual(result.total, D("0.00"))

    # 28. Large inter-state invoice: 10 x 1,25,000 = 12,50,000; IGST 2,25,000
    def test_28_large_amount(self):
        self.check(compute([line(10, 125000)], interstate=True), "1250000.00", "0.00", "0.00", "225000.00", "1475000.00")

    # 29. Credit note for part of an invoice: same rules, 1 of 3 analyses at 850 intra
    def test_29_credit_note_partial(self):
        self.check(compute([line(1, 850)], interstate=False), "850.00", "76.50", "76.50", "0.00", "1003.00")

    # 30. Inclusive price with a bill discount: discount comes off the inclusive value, then tax is extracted
    def test_30_inclusive_with_bill_discount(self):
        # 1180 - 118 = 1062 inclusive -> 900 taxable, 81 + 81
        self.check(compute([line(1, 1180)], interstate=False, inclusive=True, bill_discount=118), "900.00", "81.00", "81.00", "0.00", "1062.00")

    # 31. No rounding to rupee when switched off
    def test_31_no_round_off(self):
        self.check(compute([line(1, "100.40")], interstate=False, round_to_rupee=False), "100.40", "9.04", "9.04", "0.00", "118.48")

    # 32. Academy and industry rates on one bill (different prices, same SAC and rate)
    def test_32_mixed_prices(self):
        self.check(compute([line(2, 600), line(1, 900)], interstate=False), "2100.00", "189.00", "189.00", "0.00", "2478.00")

    # 33. Empty document is zero
    def test_33_empty(self):
        self.check(compute([], interstate=False), "0.00", "0.00", "0.00", "0.00", "0.00")


class Validation(SimpleTestCase):
    def test_discount_more_than_value(self):
        with self.assertRaises(TaxError):
            compute([line(1, 100, amt=101)], interstate=False)

    def test_bill_discount_more_than_bill(self):
        with self.assertRaises(TaxError):
            compute([line(1, 100)], interstate=False, bill_discount=101)

    def test_negative_quantity(self):
        with self.assertRaises(TaxError):
            compute([line(-1, 100)], interstate=False)

    def test_discount_percent_over_100(self):
        with self.assertRaises(TaxError):
            compute([line(1, 100, pct=101)], interstate=False)

    def test_bad_gst_rate(self):
        with self.assertRaises(TaxError):
            compute([line(1, 100, gst=101)], interstate=False)

    def test_dict_lines_accepted(self):
        result = compute([{"qty": 1, "rate": 1000, "gst_rate": 18}], interstate=True)
        self.assertEqual(result.igst, D("180.00"))


class PlaceOfSupply(SimpleTestCase):
    def test_interstate_decided_by_states_only(self):
        self.assertFalse(engine.is_interstate("33", "33"))
        self.assertTrue(engine.is_interstate("33", "29"))
        with self.assertRaises(TaxError):
            engine.is_interstate("33", "")

    def test_registered_recipient_uses_gstin_state(self):
        karnataka = valid_gstin("29ABCDE1234F1Z")
        self.assertEqual(engine.place_of_supply("33", karnataka, "33"), "29")

    def test_unregistered_uses_address_state_then_supplier(self):
        self.assertEqual(engine.place_of_supply("33", "", "32"), "32")
        self.assertEqual(engine.place_of_supply("33", "", ""), "33")


class Gstin(SimpleTestCase):
    def test_check_digit(self):
        number = valid_gstin("33AABCS1234K1Z")
        self.assertTrue(gstin.is_valid(number))
        self.assertTrue(gstin.is_valid(number.lower()))
        wrong = number[:14] + ("A" if number[14] != "A" else "B")
        self.assertFalse(gstin.is_valid(wrong))
        with self.assertRaises(ValidationError):
            gstin.validate_gstin(wrong)

    def test_known_public_example(self):
        self.assertTrue(gstin.is_valid("27AAPFU0939F1ZV"))

    def test_format_and_state(self):
        for bad in ["33AABCS1234K1Y5", "99AABCS1234K1Z5", "33AAB", ""]:
            self.assertFalse(gstin.is_valid(bad))
        gstin.validate_gstin("")  # blank is allowed (unregistered)
        self.assertEqual(gstin.state_of(valid_gstin("29ABCDE1234F1Z")), "29")


class States(SimpleTestCase):
    def test_lookup(self):
        self.assertEqual(states.code_for("Tamil Nadu"), "33")
        self.assertEqual(states.code_for("TN"), "33")
        self.assertEqual(states.code_for("karnataka"), "29")
        self.assertEqual(states.code_for("Andhra Pradesh"), "37")
        self.assertEqual(states.code_for("33"), "33")
        self.assertEqual(states.code_for("Atlantis"), "")
        self.assertEqual(states.name_of("33"), "Tamil Nadu")


class Words(SimpleTestCase):
    def test_indian_words(self):
        self.assertEqual(words.amount_in_words(D("1180")), "Rupees One Thousand One Hundred Eighty Only")
        self.assertEqual(words.amount_in_words(D("123456.50")),
                         "Rupees One Lakh Twenty-Three Thousand Four Hundred Fifty-Six and Fifty Paise Only")
        self.assertEqual(words.amount_in_words(D("10000000")), "Rupees One Crore Only")
        self.assertEqual(words.amount_in_words(D("0")), "Rupees Zero Only")
        self.assertEqual(words.amount_in_words(D("21.05")), "Rupees Twenty-One and Five Paise Only")
