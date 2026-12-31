from unittest import TestCase
from unittest.mock import patch

import frappe

from accounting_custom.accounting import salary_freeze as sf


class TestSalaryFreeze(TestCase):
	def setUp(self):
		self.person = frappe._dict(employee="E", company="C", payroll_employee="P")
		self.row = frappe._dict(employee="E", company="C", source_component="Basic Salary",
			source_account="Salary", source_cost_center="CC", amount=40, note="Hold", idx=1)
		self.run = frappe._dict(employees=[self.person], salary_freezes=[self.row],
			manual_deductions=[frappe._dict(self.row, amount=10)], allocation_summary=[
				frappe._dict(employee="E", company="C", component="Basic Salary",
					account="Salary", cost_center="CC", amount=100)])

	def test_component_limit_after_deductions(self):
		self.run.salary_freezes.append(frappe._dict(self.row, amount=50))
		self.assertEqual(sf.validate_freezes(self.run)["P"], 90)
		self.run.salary_freezes[1].amount = 50.01
		with self.assertRaises(frappe.ValidationError):
			sf.validate_freezes(self.run)

	def test_invalid_hold(self):
		for field, value in (("note", " "), ("amount", 0), ("source_cost_center", "Other"),
				("source_account", "Other"), ("company", "Other"), ("source_component", "Other")):
			with self.subTest(field=field), self.assertRaises(frappe.ValidationError):
				self.run.salary_freezes = [frappe._dict(self.row, **{field:value})]
				sf.validate_freezes(self.run)

	def test_reserve_only_selected_center(self):
		rows = [frappe._dict(employee="P",cost_center=cc,amount=100) for cc in ("CC", "Other")]
		held = {("P","CC"):sf.money("25.75")}
		self.assertEqual([r.amount for r in sf.reserve(rows, held)], [74.25,100])
		self.assertEqual(len(sf.reserve(rows, {("P","CC"):100})), 1)
		with self.assertRaises(frappe.ValidationError):
			sf.reserve(rows, {("P","CC"):101})

	@patch.object(sf.revision, "balances", return_value={"CC":100})
	@patch.object(sf, "active", return_value={("P","CC"):40})
	def test_guard(self, active, balances):
		entry = frappe._dict(name="PE")
		sf.validate_bank(entry, "P", {"CC":60})
		with self.assertRaises(frappe.ValidationError):
			sf.validate_bank(entry, "P", {"CC":61})
