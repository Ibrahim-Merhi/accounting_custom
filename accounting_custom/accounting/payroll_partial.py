"""Split a payroll settlement among earning sources without revising earnings."""
from collections import defaultdict
from decimal import Decimal

import frappe
from frappe import _

from accounting_custom.accounting import payroll_revision as rev
from accounting_custom.accounting.salary_freeze import TABLE, active


def _remark(component, account):
	# Journal Entry Account.user_remark is a no-copy field on each posted debit.
	return f"Payroll • {component} • {account}"


def _options(sources, balances, reserved, employee, reductions):
	options = []
	for (component, account, center), gross in sorted(sources.items()):
		limit = balances.get(center, 0) - reserved.get((employee, center), 0)
		remark = _remark(component, account)
		available = min(limit, gross - max(0, reductions.get((center, remark), 0)))
		if available > 0:
			options.append(dict(component=component, account=account, center=center,
				available=float(available), center_limit=float(limit)))
	return options


def available_sources(run, entry, employee):
	sources = defaultdict(Decimal)
	for a in run.allocation_summary:
		if a.payroll_employee == employee and a.company == entry.company:
			sources[a.component, a.account, a.cost_center] += rev.money(a.amount)
	reductions = defaultdict(Decimal)
	for r in entry.custom_manual_deductions:
		if r.employee == employee:
			reductions[r.source_cost_center, _remark(r.source_component, r.source_account)] += rev.money(r.amount)
	filters = {"payroll_entry": entry.name, "payroll_employee": employee, "docstatus": 1}
	for h in frappe.get_all(TABLE, filters={**filters, "released_at": ["is", "not set"]},
			fields=["source_component", "source_account", "source_cost_center", "amount"]):
		reductions[h.source_cost_center, _remark(h.source_component, h.source_account)] += rev.money(h.amount)
	for r in frappe.get_all(rev.REV, filters=filters, fields=["component", "expense_account", "cost_center",
			"previous_deductions", "revised_deductions"]):
		key = (r.cost_center, _remark(r.component, r.expense_account))
		reductions[key] += rev.money(r.revised_deductions) - rev.money(r.previous_deductions)
	balances = rev.balances(entry, employee)
	for center, remark, amount in frappe.db.sql("""
		select a.cost_center, a.user_remark, a.debit_in_account_currency
		from `tabJournal Entry Account` a join `tabJournal Entry` j on a.parent=j.name
		where j.docstatus=1 and j.voucher_type='Bank Entry' and a.reference_type='Payroll Entry'
		and a.reference_name=%s and a.party_type='Employee' and a.party=%s and a.account=%s
		and a.user_remark is not null for update
	""", (entry.name, employee, entry.payroll_payable_account)):
		reductions[center, remark] += rev.money(amount)
	return _options(sources, balances, active(entry.name), employee, reductions)


@frappe.whitelist()
def load_sources(payroll_run: str, payroll_entry: str, employee: str):
	run = rev._run(payroll_run)
	entry = frappe.get_doc("Payroll Entry", payroll_entry)
	entry.check_permission("read")
	if not any(r.payroll_employee == employee and r.company == entry.company and
			(r.source_payroll_entry == entry.name or (not r.source_payroll_entry and r.salary_slip
			and frappe.db.get_value("Salary Slip", r.salary_slip, "payroll_entry") == entry.name))
			for r in run.employees):
		frappe.throw(_("Employee does not belong to this payroll."))
	return available_sources(run, entry, employee)


def validate_parts(options, parts, payable):
	if not isinstance(parts, list) or not parts:
		frappe.throw(_("Select at least one salary account."))
	available = {(r["component"], r["account"], r["center"]): r for r in options}
	totals = defaultdict(Decimal)
	lines = []
	for part in parts:
		component, account, center = (part.get(k) for k in ("component", "account", "center"))
		option = available.pop((component, account, center), None)
		amount = rev.money(part.get("amount"))
		if not option or amount <= 0 or amount > rev.money(option["available"]):
			frappe.throw(_("Check the selected salary accounts and amounts."))
		totals[center] += amount
		if totals[center] > rev.money(option["center_limit"]):
			frappe.throw(_("Selected amounts exceed the unpaid cost center balance."))
		lines.append((center, amount, _remark(component, account)))
	total = sum(totals.values())
	if total >= rev.money(payable):
		frappe.throw(_("Enter less than the payable balance or use Pay Now."))
	return lines, total
