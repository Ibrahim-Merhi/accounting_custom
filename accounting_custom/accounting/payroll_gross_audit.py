"""Operator-only payroll summary audit. No hooks, patches or whitelisted methods."""
from collections import defaultdict
from decimal import Decimal

import frappe

from accounting_custom.accounting.payroll_gross import total_gross

RUN = "Multi Company Payroll Run"
CHILD = "Multi Company Payroll Company"


def _amount(value):
	return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _inspect(run, lock=False):
	by_company = defaultdict(list)
	for row in run.companies:
		by_company[row.company].append(row)
	names = sorted({r.salary_slip for r in run.employees if r.salary_slip})
	slips = {}
	if names:
		slips = {r.name: r for r in frappe.db.sql("""
			select name, company, employee, gross_pay, docstatus, start_date, end_date, currency
			from `tabSalary Slip` where name in %s order by name
		""" + (" for update" if lock else ""), (names,), as_dict=True)}
	for company, rows in by_company.items():
		people = [r for r in run.employees if r.company == company and r.status != "Remove"]
		stored = sum(_amount(r.gross_salary) for r in rows)
		expected = total_gross(people)
		reasons = []
		if len(rows) != 1:
			reasons.append("split company rows")
		if not people or len({r.payroll_employee for r in people}) != len(people):
			reasons.append("missing or duplicate employees")
		allocations = defaultdict(Decimal)
		for a in run.allocation_summary:
			if a.company == company:
				allocations[a.payroll_employee] += _amount(a.amount)
		slip_total = Decimal(0)
		for person in people:
			slip = slips.get(person.salary_slip)
			if not slip or slip.docstatus != 1 or (slip.company, slip.employee, slip.start_date,
					slip.end_date, slip.currency) != (company, person.payroll_employee, run.start_date,
					run.end_date, rows[0].currency):
				reasons.append("missing or mismatched submitted slips")
				continue
			slip_total += _amount(slip.gross_pay)
			if _amount(slip.gross_pay) != _amount(person.gross_salary):
				reasons.append("employee and slip gross differ")
			if allocations.get(person.payroll_employee) != _amount(person.gross_salary):
				reasons.append("employee and allocation gross differ")
		allocated = sum(allocations.values(), Decimal(0))
		if allocated != expected:
			reasons.append("allocation total differs")
		if run.docstatus != 1 or run.status != "Completed" or any(r.docstatus != 1 for r in rows):
			reasons.append("not completed and submitted")
		yield dict(payroll_run=run.name, company=company, child_ids=[r.name for r in rows],
			employees=len(people), stored=float(stored), employee_gross=float(expected),
			slip_gross=float(slip_total), allocations=float(allocated),
			net=float(sum(_amount(r.net_salary) for r in people)),
			pay_this_run=float(sum(_amount(r.pay_this_run) for r in people)),
			difference=float(expected - stored), eligible=bool(expected != stored and not reasons),
			review=sorted(set(reasons)))


def audit(payroll_run=None):
	"""SELECT only. Compare company aggregates, including legacy split rows."""
	frappe.only_for("System Manager")
	names = [payroll_run] if payroll_run else frappe.get_all(RUN, pluck="name", order_by="name")
	return [row for name in names for row in _inspect(frappe.get_doc(RUN, name))]


def correct(payroll_run, company, child_id, expected_stored, expected_gross, expected_count,
		approval=None):
	"""One explicitly approved child. Caller controls the transaction."""
	frappe.only_for("System Manager")
	if approval != f"APPROVE {payroll_run} {child_id}":
		frappe.throw("Explicit single-row approval required.")
	run = frappe.get_doc(RUN, payroll_run, for_update=True)
	run.check_permission("write")
	row = next((r for r in _inspect(run, lock=True) if r["company"] == company), None)
	if (not row or not row["eligible"] or row["child_ids"] != [child_id]
			or row["employees"] != int(expected_count)
			or _amount(row["stored"]) != _amount(expected_stored)
			or _amount(row["employee_gross"]) != _amount(expected_gross)):
		frappe.throw("Audit mismatch or unsafe historical correction. No update attempted.")
	frappe.db.sql("""
		update `tabMulti Company Payroll Company` set gross_salary=%s
		where name=%s and parent=%s and parenttype=%s and parentfield='companies'
			and company=%s and docstatus=1 and gross_salary=%s
	""", (row["employee_gross"], child_id, payroll_run, RUN, company, row["stored"]))
	if frappe.db.sql("select row_count()")[0][0] != 1:
		frappe.throw("Expected exactly one changed row. Roll back.")
	frappe.clear_document_cache(RUN, payroll_run)
	return row
