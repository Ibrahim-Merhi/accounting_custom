"""Salary holds reserve an existing payable. They never create another expense."""
from collections import defaultdict
from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import now_datetime, today

from accounting_custom.accounting import payroll_revision as revision

money = revision.money
TABLE = "Multi Company Payroll Freeze"


def validate_freezes(run):
	if not run.salary_freezes:
		return defaultdict(Decimal)
	people = {(r.employee, r.company): r for r in run.employees}
	available = defaultdict(Decimal)
	for a in run.allocation_summary:
		available[a.employee, a.company, a.component, a.account, a.cost_center] += money(a.amount)
	for r in run.manual_deductions:
		available[r.employee, r.company, r.source_component, r.source_account, r.source_cost_center] -= money(r.amount)
	totals = defaultdict(Decimal)
	for r in run.salary_freezes:
		person = people.get((r.employee, r.company))
		if not person or person.source_payroll_entry:
			frappe.throw(_("Freeze row {0}: choose an employee in a new salary calculation.").format(r.idx))
		key = (r.employee, r.company, r.source_component, r.source_account, r.source_cost_center)
		amount = money(r.amount)
		if amount <= 0 or not (r.note or "").strip() or amount > available[key]:
			frappe.throw(_("Freeze row {0}: check the reason and available component, account and cost center balance.").format(r.idx))
		available[key] -= amount
		r.payroll_employee = person.payroll_employee
		for field in ("payroll_entry", "frozen_at", "frozen_by", "released_at", "released_by", "release_draft"):
			setattr(r, field, None)
		totals[person.payroll_employee] += amount
	return totals


def bind(run):
	entries = {r.payroll_employee: r.source_payroll_entry for r in run.employees}
	for row in run.salary_freezes:
		row.payroll_entry = entries[row.payroll_employee]
		row.frozen_by = frappe.session.user
		row.frozen_at = now_datetime()


def active(entry, pending=None):
	rows = pending if pending is not None else frappe.get_all(TABLE, filters={
		"payroll_entry": entry, "docstatus": 1, "released_at": ["is", "not set"]},
		fields=["payroll_employee", "source_cost_center", "amount"])
	totals = defaultdict(Decimal)
	for row in rows:
		if pending is None or (row.payroll_entry == entry and not row.released_at):
			totals[row.payroll_employee, row.source_cost_center] += money(row.amount)
	return totals


def reserve(rows, holds):
	if not holds:
		return rows
	left = holds.copy()
	result = []
	for row in rows:
		key = row.employee, row.cost_center
		amount = money(row.amount)
		held = min(amount, left.get(key, 0))
		left[key] = left.get(key, 0) - held
		if amount > held:
			result.append(frappe._dict(row, amount=float(amount - held)))
	if any(left.values()):
		frappe.throw(_("A frozen amount exceeds the unpaid salary at its cost center."))
	return result


def validate_bank(entry, employee, amounts):
	holds = active(entry.name)
	if not any(emp == employee for emp, cc in holds) and not frappe.db.exists(TABLE, {"payroll_entry":entry.name, "payroll_employee":employee, "docstatus":1}):
		return
	balances = revision.balances(entry, employee)
	if any(value <= 0 or value > balances.get(cc, 0) - holds[employee, cc] for cc, value in amounts.items()):
		frappe.throw(_("Payment would use frozen salary for employee {0}.").format(employee))


@frappe.whitelist()
def fetch(payroll_run):
	run = revision._run(payroll_run)
	names = {r.payroll_employee:r.employee_name for r in run.employees}
	rows = [dict(id=r.name, employee=names[r.payroll_employee], payroll_employee=r.payroll_employee, company=r.company,
		component=r.source_component, account=r.source_account, center=r.source_cost_center,
		reason=r.note, amount=r.amount) for r in run.salary_freezes if not r.released_at]
	# Include full freezes created with the original revision workflow.
	latest = {}
	for r in frappe.get_all(revision.REV, filters={"payroll_run": run.name, "docstatus": 1},
			fields=["name","payroll_employee","company","instruction","reason","net_salary","paid"],
			order_by="creation asc"):
		latest[r.payroll_employee] = r
	for r in latest.values():
		if r.instruction == "Freeze" and r.net_salary > r.paid:
			rows.append(dict(id=r.name, employee=names[r.payroll_employee], payroll_employee=r.payroll_employee, company=r.company,
				component=_("Full Balance"), reason=r.reason, amount=r.net_salary-r.paid))
	return rows


def _release_rows(run, entry_name, rows):
	entry = frappe.get_doc("Payroll Entry", entry_name, for_update=True)
	entry.check_permission("write")
	if entry.docstatus != 1 or entry.custom_multi_company_payroll_run != run.name:
		frappe.throw(_("The original submitted Payroll Entry is required."))
	drafts = revision._drafts(entry_name)
	if len(drafts) > 1:
		frappe.throw(_("Multiple open Bank Entries require reconciliation."))
	account = frappe.get_cached_value("Company", entry.company, "custom_default_payroll_payment_account")
	currency = frappe.get_cached_value("Company", entry.company, "default_currency")
	bank = frappe.get_doc("Account", account) if account else None
	if not bank or bank.disabled or bank.is_group or bank.company != entry.company or bank.account_type not in ("Bank", "Cash") or bank.account_currency != currency or entry.currency != currency:
		frappe.throw(_("Check the company's default payroll payment account and currency."))
	bank.check_permission("read")
	if drafts:
		draft = frappe.get_doc("Journal Entry", drafts[0].name, for_update=True)
		if draft.docstatus or draft.company != entry.company or draft.multi_currency or draft.custom_multi_company_payroll_run != run.name:
			frappe.throw(_("The existing draft does not match the original payroll."))
	else:
		draft = frappe.get_doc(dict(doctype="Journal Entry", voucher_type="Bank Entry", company=entry.company,
			posting_date=today(), custom_multi_company_payroll_run=run.name, user_remark=_("Salary release for {0}").format(run.name)))
	pending = defaultdict(Decimal)
	for line in draft.accounts:
		if line.reference_type == "Payroll Entry" and line.reference_name == entry.name:
			pending[line.party, line.cost_center] += money(line.debit_in_account_currency)
	held = active(entry_name)
	people = {r.payroll_employee:r for r in run.employees}
	for employee in sorted({row.payroll_employee for row in rows}):
		balances = revision.balances(entry, employee)
		person = people[employee]
		last = revision.latest(entry_name, employee)
		if person.source_payroll_entry != entry_name or (last and last.instruction != "Freeze Amount"):
			frappe.throw(_("Employee payroll changed. Fetch frozen salaries again."))
		paid = money(run._paid_amount(entry_name, employee))
		if sum(balances.values()) != money(person.net_salary) - paid:
			frappe.throw(_("Reconcile submitted payroll payments before releasing salary."))
		for (emp, cc), value in held.items():
			if emp == employee and value + pending[emp, cc] > balances.get(cc, 0):
				frappe.throw(_("The draft or paid amount already uses the reserved balance."))
		released = sum(money(r.amount) for r in rows if r.payroll_employee == employee)
		person.frozen_amount = float(money(person.frozen_amount) - released)
		person.pay_this_run = float(money(person.pay_this_run) + released)
		person.status = "Partially Frozen" if person.frozen_amount else "Payment Ready"
	for row in rows:
		amount = money(row.amount)
		revision._line(draft, entry.payroll_payable_account, row.source_cost_center, amount, entry, row.payroll_employee)
		credit = next((c for c in draft.accounts if c.account == account and c.cost_center == row.source_cost_center
			and c.credit_in_account_currency and not c.party), None)
		if credit:
			credit.credit = credit.credit_in_account_currency = float(money(credit.credit_in_account_currency) + amount)
		else:
			revision._line(draft, account, row.source_cost_center, -amount)
	draft.save()
	for row in rows:
		row.released_at = now_datetime()
		row.released_by = frappe.session.user
		row.release_draft = draft.name
	return draft.name


@frappe.whitelist(methods=["POST"])
def release(payroll_run, selected):
	run = revision._run(payroll_run)
	ids = frappe.parse_json(selected)
	if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
		frappe.throw(_("Select frozen salary rows."))
	allowed = {r["id"] for r in fetch(run.name)}
	if not set(ids).issubset(allowed):
		frappe.throw(_("Selection changed or already released. Fetch frozen salaries again."))
	groups = defaultdict(list)
	for r in run.salary_freezes:
		if r.name in ids:
			groups[r.payroll_entry].append(r)
	drafts = [_release_rows(run, key, groups[key]) for key in sorted(groups)]
	if groups:
		run.flags.ignore_validate_update_after_submit = True
		run.save()
	for name in set(ids) - {r.name for rows in groups.values() for r in rows}:
		log = frappe.get_doc(revision.REV, name)
		if revision.latest(log.payroll_entry, log.payroll_employee).name != name:
			frappe.throw(_("Freeze was superseded. Fetch again."))
		changes = dict(employee=log.employee, company=log.company, gross=log.revised_gross,
			deductions=log.revised_deductions, payment_account=log.payment_account,
			instruction="Pay Now", reason=_("Release of {0}").format(name))
		plan = revision.preview(run.name, changes)
		if money(plan.release_amount) != money(log.net_salary) - money(log.paid):
			frappe.throw(_("The frozen balance has changed."))
		drafts.append(revision.apply_revision(run.name, changes, plan.token)["bank_draft"])
	return sorted(set(drafts))


def payslip_freezes(slip):
	"""Read live balances so release is not mistaken for disbursement."""
	if not slip.get("companies"):
		return None
	slip.check_permission("read")
	result = frappe._dict(lines=[], total=0, paid=0)
	for company in slip.companies:
		entry, employee = frappe.db.get_value("Salary Slip", company.salary_slip, ["payroll_entry", "employee"]) or (None, None)
		if not entry:
			continue
		rows = frappe.get_all(TABLE, filters={"docstatus": 1, "payroll_entry": entry, "payroll_employee": employee},
			fields=["source_component", "amount", "note", "released_at"], order_by="idx")
		last = frappe.db.get_value(revision.REV, {"salary_slip": company.salary_slip, "docstatus":1},
			["instruction","reason","net_salary","paid","details"], as_dict=True, order_by="creation desc")
		if last and last.instruction == "Freeze" and last.net_salary > last.paid:
			rows.append(frappe._dict(source_component=_("Full Balance"), note=last.reason, amount=last.net_salary-last.paid))
		if last and last.instruction == "Pay Now" and last.details:
			prior = frappe.parse_json(last.details).get("previous_revision")
			previous = prior and frappe.db.get_value(revision.REV, {"name":prior, "salary_slip": company.salary_slip,
				"instruction":"Freeze", "docstatus":1}, ["reason","net_salary","paid"], as_dict=True)
			if previous:
				rows.append(frappe._dict(source_component=_("Full Balance"), note=previous.reason,
					amount=previous.net_salary-previous.paid, released_at=True))
		for row in rows:
			row.company = company.company
			result.lines.append(row)
			if not row.released_at:
				result.total += row.amount
		result.paid += frappe.db.sql("""select coalesce(sum(a.debit_in_account_currency),0)
			from `tabJournal Entry Account` a join `tabJournal Entry` j on j.name=a.parent
			where j.docstatus=1 and j.voucher_type='Bank Entry' and a.reference_type='Payroll Entry'
			and a.reference_name=%s and a.party_type='Employee' and a.party=%s""", (entry,employee))[0][0]
	return result if result.lines else None
