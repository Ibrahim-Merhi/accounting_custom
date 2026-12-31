from unittest import TestCase
from unittest.mock import patch

import frappe

from accounting_custom.accounting.payroll_gross import total_gross
from accounting_custom.accounting.payroll_gross_audit import _inspect
from accounting_custom.accounting_custom.doctype.multi_company_payroll_run.multi_company_payroll_run import (
	MultiCompanyPayrollRun,
)


class TestGross(TestCase):
	def run_doc(self):
		return frappe.get_doc(dict(doctype="Multi Company Payroll Run", payroll_month="December",
			payroll_year=2026, companies=[dict(company=c, currency="USD") for c in ("Itihad", "Other")],
			employees=[dict(employee=str(i), payroll_employee=str(i), company="Itihad",
				gross_salary=480 if i else 860, pay_this_run=480 if i else 860)
				for i in range(73)] + [dict(employee="B", payroll_employee="B", company="Other",
					gross_salary=350.25, pay_this_run=50, previously_paid=100)],
			manual_deductions=[dict(employee="0", payroll_employee="0", company="Itihad", amount=20)]))

	@patch.object(MultiCompanyPayrollRun, "_scheduled_advance_deductions", side_effect=lambda emp: 100 if emp == "1" else 0)
	def test_manual_advance_and_company_split(self, scheduled):
		run = self.run_doc()
		run._refresh_employee_totals()
		run._refresh_company_totals()
		self.assertEqual(run.employees[0].deductions, 20)
		self.assertEqual(run.employees[1].deductions, 100)
		self.assertEqual(sum(r.net_salary for r in run.employees[:-1]), 35300)
		self.assertEqual(sum(r.pay_this_run for r in run.employees[:-1]), 35300)
		self.assertEqual([(c.employee_count, c.gross_salary) for c in run.companies], [(73, 35420), (1, 350.25)])
		run.employees[2].pay_this_run = 0
		run._refresh_company_totals()
		self.assertEqual(run.companies[0].gross_salary, 35420)

	def test_submission_recalculates_in_place(self):
		run = self.run_doc()
		run.companies[0].gross_salary = 35300
		original = run.companies[0]
		run.docstatus = 1
		with patch.object(run, "_map_and_validate_deductions"), patch.object(run, "_refresh_employee_totals"), \
				patch.object(run, "_validate_company_rows"), patch.object(run, "_validate_payroll_prerequisites"):
			run.validate()
		self.assertIs(run.companies[0], original)
		self.assertEqual(original.gross_salary, 35420)

	def test_carried_payment_keeps_gross_and_paid_amount(self):
		run = self.run_doc()
		run.set("employees", [dict(employee="A", payroll_employee="A", company="Itihad",
			gross_salary=450, net_salary=450, previously_paid=300, pay_this_run=150,
			source_payroll_entry="PE", salary_slip="S")])
		slip = frappe._dict(name="S", employee="A", company="Itihad", payroll_entry="PE",
			gross_pay=550, net_pay=450)
		with patch.object(frappe, "get_all", return_value=[slip]), patch.object(run, "_scheduled_advance_deductions") as schedule:
			run._refresh_employee_totals()
			run._refresh_company_totals()
			schedule.assert_not_called()
		self.assertEqual(run.companies[0].gross_salary, 550)
		self.assertEqual(run.employees[0].net_salary, 450)
		self.assertEqual(run.employees[0].pay_this_run, 150)

	def test_removed_and_revised_employee(self):
		run = self.run_doc()
		run.employees[0].status = "Remove"
		run.employees[1].gross_salary = 510
		self.assertEqual(total_gross(run.employees[:-1]), 34590)

	def test_audit_checks_slips_and_allocations_without_writes(self):
		run = self.run_doc()
		run.set("companies", [dict(company="Itihad", currency="USD", gross_salary=35300, docstatus=1)])
		run.docstatus, run.status = 1, "Completed"
		slips = []
		for row in run.employees[:-1]:
			row.salary_slip = row.employee
			slips.append(frappe._dict(name=row.salary_slip, company=row.company, employee=row.payroll_employee,
				currency="USD", docstatus=1, gross_pay=row.gross_salary))
			run.append("allocation_summary", dict(company=row.company, payroll_employee=row.payroll_employee, amount=row.gross_salary))
		with patch.object(frappe.db, "sql", return_value=slips) as sql:
			result = next(_inspect(run))
			self.assertTrue(result["eligible"], result)
			self.assertEqual(result["difference"], 120)
			slips[0].gross_pay -= 1
			self.assertFalse(next(_inspect(run))["eligible"])
			self.assertTrue(all(c.args[0].strip().lower().startswith("select") for c in sql.call_args_list))

	def test_refresh_preserves_company_gross(self):
		run = self.run_doc()
		run.employees[0].source_payroll_entry = "PE"
		run._refresh_company_totals()
		with patch.object(frappe, "get_all", side_effect=[
			[frappe._dict(name="S", employee="0", net_pay=740)], ["J"]
		]), patch(MultiCompanyPayrollRun.__module__ + ".sync_consolidated_payslip"):
			run._refresh_generated_documents()
		self.assertEqual(run.employees[0].net_salary, 740)
		self.assertEqual(run.companies[0].gross_salary, 35420)

	def test_revision_updates_only_affected_company(self):
		from accounting_custom.accounting import payroll_revision as rev
		run = self.run_doc()
		run._refresh_company_totals()
		run.append("allocation_summary", dict(company="Itihad", payroll_employee="0", amount=860))
		plan = frappe._dict(company="Itihad", employee="0", payroll_employee="0",
			revised_gross=900, previous_gross=860, revised_deductions=20, net_salary=880,
			instruction="Pay Now", allocation=0, paid=500, release_amount=380)
		with patch.object(frappe, "new_doc"), patch.object(rev, "sync_consolidated_payslip"), patch.object(run, "save"):
			rev._record(run, frappe._dict(name="PE"), plan)
		self.assertEqual([c.gross_salary for c in run.companies], [35460, 350.25])

	def test_employee_loading_and_draft_save(self):
		from contextlib import ExitStack
		run = self.run_doc()
		run.set("manual_deductions", [])
		profile = frappe._dict(name="Profile", employee="E", employee_name="Employee")
		allocation = frappe._dict(company="Itihad", component="Basic", amount=500)
		def get_value(doctype, *args, **kwargs):
			return ("Payable", "USD") if doctype == "Company" else None

		with ExitStack() as stack:
			stack.enter_context(patch.object(run, "check_permission"))
			stack.enter_context(patch.object(run, "save", side_effect=run.validate))
			stack.enter_context(patch.object(run, "_validate_company_rows"))
			stack.enter_context(patch.object(run, "_existing_salary_slip", return_value=None))
			stack.enter_context(patch.object(run, "_scheduled_advance_deductions", return_value=100))
			stack.enter_context(patch("accounting_custom.accounting.salary_advance.ensure_paid_installment_schedules"))
			stack.enter_context(patch(MultiCompanyPayrollRun.__module__ + ".get_payroll_employee", return_value="PAY"))
			stack.enter_context(patch.object(frappe, "get_cached_value", return_value=None))
			stack.enter_context(patch.object(frappe, "get_all", side_effect=[[], [], ["Profile"], [allocation]]))
			stack.enter_context(patch.object(frappe.db, "get_value", side_effect=get_value))
			stack.enter_context(patch.object(frappe.db, "sql", return_value=[profile]))
			run.get_employees()
		self.assertEqual(run.companies[0].gross_salary, 500)
		self.assertEqual(run.employees[0].pay_this_run, 400)
