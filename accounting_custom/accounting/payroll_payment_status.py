"""Read-only settlement status for the employees included in a payroll run."""
from collections import defaultdict

import frappe
from frappe.utils import flt


def summarize(employees, salaries, payments, holds, drafts=None, reserved=None, gross=None):
	result = defaultdict(lambda: dict(unpaid=0, frozen=0, deferred=0, recovery=0,
		missing=0, paid=0, outstanding=0, net=0, gross=0, draft=False, details=[]))
	seen = set()
	for row in employees:
		key = (row.source_payroll_entry, row.payroll_employee)
		stats = result[row.company]
		if not all(key) or key not in salaries:
			if row.status != "Remove":
				stats["missing"] += 1
			continue
		if key in seen:
			continue
		seen.add(key)
		net, instruction = salaries[key]
		stats["net"] = flt(stats["net"] + net, 2)
		if gross is not None:
			stats["gross"] = flt(stats["gross"] + gross[key], 2)
		paid, draft = payments.get(key, (0, False))
		stats["draft"] |= bool(draft)
		balance = flt(net - paid, 2)
		if balance < 0:
			stats["recovery"] += 1
		if paid > 0:
			stats["paid"] += 1
		if balance > 0:
			stats["unpaid"] += 1
			stats["outstanding"] = flt(stats["outstanding"] + balance, 2)
			state = "Unpaid"
			if key in holds or instruction == "Freeze":
				state = "Frozen"
				stats["frozen"] += 1
			elif instruction == "Defer" or (not instruction and row.status == "Deferred"):
				stats["deferred"] += 1
				state = "Deferred"
			held = balance if instruction == "Freeze" else (reserved or {}).get(key, 0)
			stats["details"].append(dict(employee=row.employee, employee_name=row.employee_name,
				payroll_employee=row.payroll_employee, payroll_entry=row.source_payroll_entry,
				net=net, paid=paid, balance=balance, payable=max(0, flt(balance-held, 2)), state=state, draft=bool(draft),
				drafts=(drafts or {}).get(key, [])))
	return dict(result)


@frappe.whitelist()
def company_status(payroll_run: str):
	run = frappe.get_doc("Multi Company Payroll Run", payroll_run)
	run.check_permission("read")
	if run.docstatus != 1:
		return {}
	# Earlier runs stored only the slip link on each employee row.
	legacy = [r for r in run.employees if r.salary_slip and not r.source_payroll_entry]
	if legacy:
		links = {s.name: s for s in frappe.get_all("Salary Slip",
			filters={"name": ["in", [r.salary_slip for r in legacy]], "docstatus": 1},
			fields=["name", "company", "employee", "payroll_entry"])}
		for row in legacy:
			slip = links.get(row.salary_slip)
			if slip and slip.company == row.company and slip.employee == row.payroll_employee:
				row.source_payroll_entry = slip.payroll_entry
	entries = sorted({r.source_payroll_entry for r in run.employees if r.source_payroll_entry})
	if not entries:
		return {}
	filters = {"payroll_entry": ["in", entries], "docstatus": 1}
	slips = frappe.get_all("Salary Slip", filters=filters,
		fields=["payroll_entry", "employee", "net_pay", "gross_pay"])
	salaries = {(s.payroll_entry, s.employee): (s.net_pay, None) for s in slips}
	gross = {(s.payroll_entry, s.employee): s.gross_pay for s in slips}
	# Include older revisions that predate in-place salary slip synchronization.
	for r in frappe.get_all("Payroll Run Revision", filters=filters,
			fields=["payroll_entry", "payroll_employee", "net_salary", "revised_gross", "instruction"], order_by="creation asc"):
		key = (r.payroll_entry, r.payroll_employee)
		if key in salaries:
			salaries[key] = (r.net_salary, r.instruction)
			gross[key] = r.revised_gross
	reserved = defaultdict(float)
	for h in frappe.get_all("Multi Company Payroll Freeze",
		filters={**filters, "released_at": ["is", "not set"]}, fields=["payroll_entry", "payroll_employee", "amount"]):
		reserved[h.payroll_entry, h.payroll_employee] += h.amount
	payments = frappe.db.sql("""
		select a.reference_name, a.party,
			sum(case when j.docstatus=1 then a.debit_in_account_currency - a.credit_in_account_currency else 0 end),
			j.docstatus, j.name
		from `tabJournal Entry Account` a
		join `tabJournal Entry` j on j.name=a.parent
		join `tabPayroll Entry` p on p.name=a.reference_name and p.company=j.company
		where a.reference_type='Payroll Entry' and a.reference_name in %s and a.party_type='Employee'
			and a.account=p.payroll_payable_account and j.voucher_type='Bank Entry' and j.docstatus<2
		group by a.reference_name, a.party, j.docstatus, j.name
	""", (entries,))
	drafts = defaultdict(list)
	paid = defaultdict(float)
	names = [name for _, _, _, status, name in payments if not status]
	visible = set(frappe.get_list("Journal Entry", filters={"name": ["in", names]},
		pluck="name", limit_page_length=0)) if names else set()
	for entry, employee, amount, status, name in payments:
		key = (entry, employee)
		if status:
			paid[key] += flt(amount)
		else:
			links = drafts[key]
			if name in visible:
				links.append(name)
	result = summarize(run.employees, salaries,
		{key: (flt(paid[key], 2), key in drafts) for key in paid.keys() | drafts.keys()}, set(reserved), drafts, reserved, gross)
	for company, stats in result.items():
		stats["payment_account"] = frappe.db.get_value("Company", company, "custom_default_payroll_payment_account")
	return result
