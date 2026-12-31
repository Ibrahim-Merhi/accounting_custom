from unittest import TestCase
from unittest.mock import patch

import frappe

from accounting_custom.accounting import payroll_revision as rev


class TestPayrollRevision(TestCase):
	def test_money_and_difference(self):
		self.assertEqual(rev.calculate(rev.money("600.01"), 50, 550, "Pay Now")[1], rev.money("0.01"))
		self.assertEqual(rev.calculate(600, 50, 550, "Pay Now"), (550, 0, 0))
		self.assertEqual(rev.calculate(500, 50, 550, "Pay Now"), (450, 0, 100))
		self.assertEqual(rev.calculate(500, 10, 100, "Freeze"), (490, 0, 0))
		for invalid in ("NaN", "Infinity", "1.005", "invalid"):
			with self.assertRaises(frappe.ValidationError):
				rev.money(invalid)

	@patch.object(rev, "today", return_value="2026-12-31")
	def test_defer(self, _):
		self.assertEqual(rev.calculate(800, 0, 0, "Defer", "2027-01-15"), (800, 0, 0))
		for date in (None, "2026-12-31"):
			with self.assertRaises(frappe.ValidationError):
				rev.calculate(800, 0, 0, "Defer", date)

	@patch.object(rev, "_run")
	@patch.object(rev, "_plan")
	@patch.object(rev, "_adjust")
	def test_stale_preview(self, adjust, plan, run):
		plan.return_value = frappe._dict(token="new")
		with self.assertRaises(frappe.ValidationError):
			rev.apply_revision("run", {}, "old")
		adjust.assert_not_called()

	@patch.object(frappe, "get_cached_value", return_value="Bank")
	def test_shared_draft(self, _):
		entry = frappe._dict(name="P", payroll_payable_account="Payable")
		def debit(employee, amount):
			return frappe._dict(party=employee, account="Payable", reference_type="Payroll Entry",
				reference_name="P", cost_center="CC", debit_in_account_currency=amount, exchange_rate=1)
		credit = frappe._dict(account="Cash", credit_in_account_currency=120, cost_center="CC", exchange_rate=1)
		rows = [debit("A", 100), debit("B", 20), credit]
		rev._remove_draft_lines(frappe._dict(accounts=rows, remove=rows.remove), entry, "A")
		self.assertEqual(len(rows), 2)
		self.assertEqual(rows[0].party, "B")
		self.assertEqual(credit.credit_in_account_currency, 20)

	@patch.object(frappe, "get_doc")
	@patch.object(rev, "latest")
	@patch.object(rev, "balances")
	def test_bank_guard(self, balances, latest, get_doc):
		get_doc.return_value = frappe._dict(payroll_payable_account="Payable")
		line = frappe._dict(reference_type="Payroll Entry", reference_name="P", party_type="Employee",
			party="E", account="Payable", cost_center="CC", debit_in_account_currency=100)
		journal = frappe._dict(voucher_type="Bank Entry", accounts=[line])
		latest.return_value = frappe._dict(instruction="Freeze", name="R")
		with self.assertRaises(frappe.ValidationError):
			rev.check_bank_submission(journal)
		latest.return_value.instruction = "Pay Now"
		balances.return_value = {"CC": 100}
		rev.check_bank_submission(journal)
		journal.accounts.append(line)
		with self.assertRaises(frappe.ValidationError):
			rev.check_bank_submission(journal)
