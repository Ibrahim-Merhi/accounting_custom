from unittest import TestCase

import frappe

from accounting_custom.accounting.payroll_payment_status import summarize


class TestSettlement(TestCase):
	def setUp(self):
		self.rows = [frappe._dict(company="C", source_payroll_entry="P", payroll_employee=e)
			for e in ("A", "B")]
		self.salaries = {("P", e): (100, None) for e in ("A", "B")}

	def test_overpayment_does_not_cover_another_employee(self):
		stats = summarize(self.rows, self.salaries, {("P", "A"): (200, False)}, {("P", "B")})["C"]
		self.assertEqual((stats["unpaid"], stats["frozen"], stats["recovery"]), (1, 1, 1))

	def test_partial_payment_with_draft_and_deferred_salary(self):
		self.salaries["P", "B"] = (100, "Defer")
		stats = summarize(self.rows, self.salaries, {("P", "A"): (99.99, True)}, set())["C"]
		self.assertEqual((stats["unpaid"], stats["deferred"], stats["outstanding"]), (2, 1, 100.01))
		self.assertTrue(stats["draft"])

	def test_fully_paid_and_missing_slip(self):
		payments = {key: (100, False) for key in self.salaries}
		stats = summarize(self.rows, self.salaries, payments, set())["C"]
		self.assertEqual((stats["paid"], stats["unpaid"], stats["missing"]), (2, 0, 0))
		del self.salaries["P", "B"]
		self.assertEqual(summarize(self.rows, self.salaries, payments, set())["C"]["missing"], 1)

	def test_unpaid_details_match_company_and_employee_draft(self):
		drafts = {("P", "B"): ["JV2"]}
		stats = summarize(self.rows, self.salaries,
			{("P", "A"): (100, False), ("P", "B"): (40, True)}, {("P", "B")}, drafts)["C"]
		self.assertEqual(len(stats["details"]), 1)
		row = stats["details"][0]
		self.assertEqual((row["payroll_employee"], row["drafts"], row["state"]), ("B", ["JV2"], "Frozen"))
		self.assertEqual(row["balance"], 60)
		self.assertEqual(stats["outstanding"], row["balance"])

	def test_net_salary_is_independent_of_bank_payments(self):
		gross = {("P", "A"): 35000, ("P", "B"): 420}
		salaries = {("P", "A"): (34900, None), ("P", "B"): (400, None)}
		stats = summarize(self.rows, salaries, {("P", "A"): (26510, False)}, set(), gross=gross)["C"]
		self.assertEqual((stats["gross"], stats["net"], stats["outstanding"]), (35420, 35300, 8790))
