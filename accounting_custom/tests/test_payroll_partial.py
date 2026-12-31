from unittest import TestCase

import frappe

from accounting_custom.accounting.payroll_partial import _options, _remark, validate_parts


class TestPartialPayment(TestCase):
	def setUp(self):
		self.sources = {("Basic", "Salary", "A"): 400, ("Transport", "Travel", "A"): 100}
		self.options = _options(self.sources, {"A": 500}, {}, "EMP", {})

	def test_multiple_accounts_and_repeat_payment(self):
		lines, total = validate_parts(self.options, [
			dict(self.options[0], amount="300.00"), dict(self.options[1], amount="25.50")
		], 500)
		self.assertEqual(float(total), 325.50)
		paid = {(center, remark): amount for center, amount, remark in lines}
		remaining = _options(self.sources, {"A": 500-total}, {}, "EMP", paid)
		self.assertEqual([r["available"] for r in remaining], [100, 74.50])

	def test_hold_and_deduction(self):
		options = _options(self.sources, {"A":480}, {("EMP", "A"):50}, "EMP",
			{("A", _remark("Basic", "Salary")):70})
		self.assertEqual([r["available"] for r in options], [330, 100])

	def test_invalid_selection(self):
		part = dict(self.options[0], amount=300)
		for parts in ([], [part, part], [dict(part, amount=0)], [dict(part, amount=-1)],
				[dict(part, amount=401)], [dict(part, amount=3.001)], [dict(part, center="Other")],
				[dict(part, account="Other")], [dict(part, amount=400), dict(self.options[1], amount=100)]):
			with self.assertRaises(frappe.ValidationError):
				validate_parts(self.options, parts, 500)

	def test_shared_center_limit(self):
		options = _options(self.sources, {"A": 320}, {}, "EMP", {})
		with self.assertRaises(frappe.ValidationError):
			validate_parts(options, [dict(options[0], amount=300), dict(options[1], amount=30)], 500)
