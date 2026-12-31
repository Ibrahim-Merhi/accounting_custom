"""Record confirmed payroll disbursements without submitting other employees' drafts."""
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import getdate, today

from accounting_custom.accounting import payroll_revision as rev
from accounting_custom.accounting.payroll_payment_status import company_status
from accounting_custom.accounting.payroll_partial import available_sources, validate_parts
from accounting_custom.accounting.salary_freeze import active


def _selection(stats, selected):
	available = {(r["payroll_entry"], r["payroll_employee"]): r for r in stats["details"]}
	if not isinstance(selected, list) or not selected:
		frappe.throw(_("Select at least one employee."))
	groups = defaultdict(list)
	for item in selected:
		key = (item.get("payroll_entry"), item.get("payroll_employee"))
		row = available.pop(key, None)
		if (not row or row["payable"] <= 0 or rev.money(item.get("amount")) != rev.money(row["payable"])
				or item.get("state") != row["state"]):
			frappe.throw(_("Payment selection changed. Reopen the unpaid balances."))
		data = frappe._dict(row)
		if "parts" in item:
			if not item["parts"]:
				frappe.throw(_("Select at least one salary account."))
			data.parts = item["parts"]
		groups[key[0]].append(data)
	return groups


def _detach(entry, employees, account, run):
	drafts = rev._drafts(entry.name)
	if not drafts:
		return None
	if len(drafts) != 1:
		frappe.throw(_("Multiple open Bank Entries require reconciliation."))
	draft = frappe.get_doc("Journal Entry", drafts[0].name, for_update=True)
	lines = [a for a in draft.accounts if a.reference_type == "Payroll Entry"
		and a.reference_name == entry.name and a.party in employees]
	if not lines:
		return None
	draft.check_permission("write")
	if (draft.docstatus or draft.multi_currency or draft.company != entry.company
			or draft.custom_multi_company_payroll_run not in (None, "", run.name)):
		frappe.throw(_("Check the existing payroll Bank Entry before paying."))
	centers = {a.cost_center for a in lines}
	if any(a.cost_center in centers and a.credit_in_account_currency and a.account != account
			for a in draft.accounts):
		frappe.throw(_("Draft funding differs from the selected payment account."))
	for employee in sorted(employees):
		rev._remove_draft_lines(draft, entry, employee)
	if draft.accounts:
		draft.save()
		return None
	return draft


def _pay_entry(run, entry, rows, account):
	employees = {r.payroll_employee for r in rows}
	holds = active(entry.name)
	draft = _detach(entry, employees, account, run)
	journal = draft or frappe.new_doc("Journal Entry")
	journal.update(dict(voucher_type="Bank Entry", company=entry.company, posting_date=today(),
		custom_multi_company_payroll_run=run.name, cheque_date=today(),
		cheque_no=journal.cheque_no or run.name, user_remark=_("Confirmed salary payment for {0}").format(run.name)))
	credits = defaultdict(lambda: rev.money(0))
	for row in rows:
		employee = row.payroll_employee
		person = next(r for r in run.employees if r.company == entry.company and r.payroll_employee == employee
			and (r.source_payroll_entry or entry.name) == entry.name)
		prior = rev.latest(entry.name, employee)
		if prior and prior.instruction == "Defer":
			plan = rev._plan(run, frappe._dict(employee=row.employee, company=entry.company,
				instruction="Pay Now", gross=prior.revised_gross, deductions=prior.revised_deductions,
				reason=_("Confirmed payment of deferred salary"), payment_account=account))
			rev._record(run, entry, plan, save_run=False)
		balances = rev.balances(entry, employee)
		remaining = rev.money(row.payable)
		if sum(balances.values()) != rev.money(row.balance):
			frappe.throw(_("Payroll payable does not reconcile to the unpaid balance."))
		if row.parts:
			lines, payment = validate_parts(available_sources(run, entry, employee), row.parts, remaining)
			for center, part, remark in lines:
				line = rev._line(journal, entry.payroll_payable_account, center, part, entry, employee)
				line.user_remark = remark
				credits[center] += part
			row.payable = float(payment)
			remaining = 0
		for center, balance in balances.items():
			part = min(remaining, balance - holds[employee, center])
			if part > 0:
				rev._line(journal, entry.payroll_payable_account, center, part, entry, employee)
				credits[center] += part
				remaining -= part
		if remaining:
			frappe.throw(_("Payment would exceed the available salary."))
		person.source_payroll_entry = entry.name
		person.previously_paid = float(rev.money(row.paid) + rev.money(row.payable))
		person.deferred_amount = 0
		person.status = "Frozen" if row.payable < row.balance else "Paid"
		if row.parts:
			person.status = "Partially Paid"
			person.pay_this_run = person.previously_paid
			person.deferred_amount = float(rev.money(row.balance) - rev.money(row.payable)
				- sum(value for (emp, _center), value in holds.items() if emp == employee))
		elif person.status == "Paid":
			person.pay_this_run = row.net
	for center, amount in credits.items():
		rev._line(journal, account, center, -amount)
	if any(r.employee in employees for r in entry.custom_bank_payment_allocations):
		entry.set("custom_bank_payment_allocations", [r for r in entry.custom_bank_payment_allocations
			if r.employee not in employees])
		entry.flags.ignore_validate_update_after_submit = True
		entry.save()
	journal.save()
	journal.check_permission("submit")
	# Stay in the request transaction even for large payrolls.
	journal._submit()
	if frappe.db.get_value("Journal Entry", journal.name, "docstatus") != 1:
		frappe.throw(_("Bank Entry was not submitted."))
	for row in rows:
		balance = sum(rev.balances(entry, row.payroll_employee).values())
		if balance != rev.money(row.balance) - rev.money(row.payable):
			frappe.throw(_("Payroll balance did not reconcile after payment."))
	return journal.name


@frappe.whitelist(methods=["POST"])
def pay_selected(payroll_run: str, company: str, account: str, selected):
	run = rev._run(payroll_run)
	if getdate(run.start_date) > getdate(today()):
		frappe.throw(_("Cannot pay a future payroll period."))
	stats = company_status(run.name).get(company)
	if not stats or not account or stats["payment_account"] != account:
		frappe.throw(_("Check the company payroll payment account."))
	bank = frappe.get_doc("Account", account)
	bank.check_permission("read")
	if (bank.company != company or bank.disabled or bank.is_group or bank.account_type not in ("Cash", "Bank")
			or bank.account_currency != frappe.db.get_value("Company", company, "default_currency")):
		frappe.throw(_("Select an enabled company Bank or Cash account in payroll currency."))
	groups = _selection(stats, frappe.parse_json(selected))
	journals = []
	for name in sorted(groups):
		entry = frappe.get_doc("Payroll Entry", name, for_update=True)
		entry.check_permission("read")
		if entry.company != company or entry.docstatus != 1 or entry.currency != bank.account_currency:
			frappe.throw(_("Check Payroll Entry company, currency and status."))
		journals.append(_pay_entry(run, entry, groups[name], account))
	run.flags.ignore_validate_update_after_submit = True
	run.save()
	return journals
