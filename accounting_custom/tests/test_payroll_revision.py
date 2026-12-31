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

	def test_revision_reduces_only_manual_deductions(self):
		from accounting_custom.accounting.payroll_slip_sync import _deductions
		advance = frappe._dict(amount=50, additional_salary="ADV")
		manual = frappe._dict(amount=30, additional_salary="MAN")
		slip = frappe._dict(deductions=[advance, manual], employee="A", get_component_totals=lambda _: 80)
		entry = frappe._dict(custom_manual_deductions=[frappe._dict(employee="A", additional_salary="MAN")])
		_deductions(slip, entry, rev.money(55))
		self.assertEqual((advance.amount, manual.amount), (50, 5))

	def test_revision_preserves_other_earnings(self):
		from accounting_custom.accounting.payroll_slip_sync import _earnings
		basic = frappe._dict(amount=450, salary_component="Basic Salary")
		transport = frappe._dict(amount=100, salary_component="Transportation")
		_earnings(frappe._dict(earnings=[basic, transport]), frappe._dict(
			component="Basic Salary", previous_gross=550, revised_gross=600))
		self.assertEqual((basic.amount, transport.amount), (500, 100))

	@patch.object(frappe, "get_all")
	def test_totals_exclude_future_periods(self, get_all):
		from accounting_custom.accounting.payroll_slip_sync import _refresh_totals
		date = frappe.utils.getdate
		get_all.side_effect = [
			[frappe._dict(name="prior", gross_pay=200, net_pay=190, start_date=date("2026-01-01"))],
			[frappe._dict(salary_component="Salary", total=200)],
		]
		slip = frappe._dict(employee="A", company="C", gross_pay=500, net_pay=450,
			start_date=date("2026-02-01"), earnings=[frappe._dict(amount=500, salary_component="Salary")],
			deductions=[], flags=frappe._dict(), save=lambda **kwargs: None,
			get_year_to_date_period=lambda: (date("2026-01-01"), date("2026-12-31")))
		_refresh_totals(slip)
		self.assertEqual(get_all.call_args_list[0].kwargs["filters"]["end_date"], ["<", slip.start_date])
		self.assertEqual((slip.year_to_date, slip.month_to_date, slip.earnings[0].year_to_date), (640, 450, 700))

	@patch.object(rev, "_plan")
	def test_duplicate_batch_employee_is_blocked(self, plan):
		row = frappe._dict(employee="A", company="C")
		with self.assertRaises(frappe.ValidationError):
			rev._batch_plans(frappe._dict(employees=[row]), [row, row])

	@patch.object(rev, "_apply_plan")
	@patch.object(rev, "_batch_plans")
	@patch.object(rev, "_run")
	def test_stale_batch_never_writes(self, run, plans, apply):
		plans.return_value = [frappe._dict(token="first"), frappe._dict(token="changed")]
		with self.assertRaises(frappe.ValidationError):
			rev.apply_batch("run", [], ["first", "old"])
		apply.assert_not_called()

	@patch.object(rev, "_apply_plan")
	@patch.object(rev, "_batch_plans")
	@patch.object(rev, "_run")
	def test_batch_funds_shared_draft_first_and_saves_run_once(self, run, plans, apply):
		plans.return_value = [frappe._dict(token=str(i), release_amount=i%2) for i in range(20)]
		rev.apply_batch("run", [], [p.token for p in plans.return_value])
		self.assertEqual([c.args[1].release_amount for c in apply.call_args_list], [1]*10 + [0]*10)
		run.return_value.save.assert_called_once()
