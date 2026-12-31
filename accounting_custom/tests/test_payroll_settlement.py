from unittest import TestCase
from unittest.mock import patch

import frappe

from accounting_custom.accounting.payroll_settlement import _selection
from accounting_custom.accounting.payroll_revision import _revision_sources


class TestSettlementSelection(TestCase):
	def setUp(self):
		self.row = dict(payroll_entry="PE", payroll_employee="A", state="Unpaid", payable=42)
		self.stats = dict(details=[self.row, dict(self.row, payroll_employee="B")])
		self.request = dict(self.row, amount=42)

	def test_independent_partial_payments(self):
		requests = [dict(self.request, payroll_employee=employee, parts=[dict(account=account, amount=amount)])
			for employee, account, amount in [("A", "Basic", "20"), ("B", "Transport", "10")]]
		rows = _selection(self.stats, requests)["PE"]
		self.assertEqual([(r.payroll_employee, r.parts[0]["account"], r.parts[0]["amount"]) for r in rows],
			[("A", "Basic", "20"), ("B", "Transport", "10")])

	def test_subset_uses_server_values(self):
		groups = _selection(self.stats, [dict(self.request, payable=999)])
		self.assertEqual([(r.payroll_employee, r.payable) for r in groups["PE"]], [("A", 42)])

	def test_duplicate_stale_or_foreign_selection(self):
		for selection in ([], [self.request, self.request], [dict(self.request, amount=41)],
				[dict(self.request, payroll_entry="OTHER")], [dict(self.request, state="Deferred")]):
			with self.assertRaises(frappe.ValidationError):
				_selection(self.stats, selection)

	def test_fully_frozen_cannot_be_paid(self):
		self.row.update(payable=0, state="Frozen")
		with self.assertRaises(frappe.ValidationError):
			_selection(self.stats, [dict(self.request, amount=0, state="Frozen")])

	@patch.object(frappe, "get_all", return_value=[])
	def test_allocation_filter_is_per_payroll_employee(self, _):
		row = frappe._dict(payroll_employee="A", amount=40, source_account="Expense",
			source_component="Basic", source_cost_center="Center")
		run = frappe._dict(name="Run", manual_deductions=[row], salary_freezes=[
			frappe._dict({**row, "payroll_employee":"B", "source_account":"Transport"})])
		self.assertEqual(_revision_sources(run)["A"], [("Expense", "Center", "Basic")])
