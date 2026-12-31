"""Append-only payroll corrections. Synchronize slips and preserve posted bank vouchers."""
import hashlib
from collections import defaultdict
from decimal import Decimal, InvalidOperation

import frappe
from frappe import _
from frappe.utils import getdate, today

from accounting_custom.accounting.consolidated_payslip import sync_consolidated_payslip
from accounting_custom.accounting.employee_profile import get_payroll_employee
from accounting_custom.accounting.payroll_gross import total_gross

REV = "Payroll Run Revision"
RUN = "Multi Company Payroll Run"


def money(value):
	try:
		number = Decimal(str(value if value not in (None, "") else 0))
		if number.is_finite() and number == number.quantize(Decimal("0.01")):
			return number
	except InvalidOperation:
		pass
	frappe.throw(_("Enter a valid amount with at most two decimal places."))


def calculate(gross, deductions, paid, instruction, due_date=None):
	net = gross - deductions
	if min(gross, deductions, net, paid) < 0:
		frappe.throw(_("Salary and balances cannot be negative."))
	if instruction not in ("Pay Now", "Freeze", "Defer", "Remove", "Freeze Amount"):
		frappe.throw(_("Invalid payment instruction."))
	if instruction == "Defer" and (not due_date or getdate(due_date) <= getdate(today())):
		frappe.throw(_("Choose a future payment date."))
	return net, max(net - paid, 0) if instruction == "Pay Now" else 0, max(paid - net, 0)


def latest(entry, employee):
	return frappe.db.get_value(REV, {"payroll_entry": entry, "payroll_employee": employee, "docstatus": 1},
		"*", as_dict=True, order_by="creation desc", for_update=True)


def _run(name):
	frappe.only_for(["Accounts Manager", "System Manager"])
	if not isinstance(name, str) or not name:
		frappe.throw(_("Select a payroll run."))
	run = frappe.get_doc(RUN, name, for_update=True)
	run.check_permission("write")
	if run.docstatus != 1 or run.status != "Completed":
		frappe.throw(_("Only completed payrolls can be revised."))
	return run


def _allocations(run, employee, company):
	revision = frappe.db.sql("""select name from `tabEmployee Salary Revision`
		where employee=%s and effective_from<=%s and (effective_to is null or effective_to>=%s)
		order by effective_from desc, revision_number desc limit 1""",
		(employee, run.start_date, run.start_date))
	if not revision:
		return []
	return frappe.get_all("Employee Salary Revision Allocation",
		filters={"parent": revision[0][0], "company": company, "parenttype": "Employee Salary Revision"},
		fields=["component", "account", "cost_center", "amount", "parent as salary_revision"], order_by="idx")


def _context(run, employee, company):
	if not isinstance(employee, str) or not isinstance(company, str):
		frappe.throw(_("Select an employee and company."))
	if not any(c.company == company for c in run.companies):
		frappe.throw(_("Select a company included in this payroll."))
	frappe.get_doc("Company", company).check_permission("read")
	row = next((r for r in run.employees if r.employee == employee and r.company == company), None)
	identity = row.payroll_employee if row else get_payroll_employee(employee, company)
	if not identity:
		frappe.throw(_("No payroll identity for this company."))
	person = frappe.get_doc("Employee", identity, for_update=True)
	if person.company != company or (person.custom_master_employee or identity) != employee:
		frappe.throw(_("Payroll identity mismatch."))
	data = frappe._dict(employee=employee, employee_name=person.employee_name, company=company, payroll_employee=identity, payroll_run=run.name,
		paid=0, previous_gross=0, previous_deductions=0, added=int(not row), protected=0,
		currency=frappe.db.get_value("Company", company, "default_currency"),
		payment_account=frappe.db.get_value("Company", company, "custom_default_payroll_payment_account"),
		allocations=[], version=str(run.modified))
	if not row:
		master = frappe.get_doc("Employee", employee)
		master.check_permission("read")
		for emp in (master, person):
			if (emp.relieving_date and getdate(emp.relieving_date) < getdate(run.start_date)) or (
				emp.date_of_joining and getdate(emp.date_of_joining) > getdate(run.end_date)):
				frappe.throw(_("Employee is outside the payroll period."))
		if frappe.db.exists("Salary Slip", {"employee": identity, "docstatus": ["<", 2],
				"start_date": ["<=", run.end_date], "end_date": [">=", run.start_date]}):
			frappe.throw(_("A salary slip already covers this employee and period."))
		data.allocations = _allocations(run, employee, company)
		data.previous_gross = float(sum(money(a.amount) for a in data.allocations))
		data.protected = data.previous_deductions = float(run._scheduled_advance_deductions(identity))
	else:
		if not row.source_payroll_entry and row.salary_slip:
			# Legacy runs linked only the submitted salary slip.
			row.source_payroll_entry = frappe.db.get_value("Salary Slip", {
				"name": row.salary_slip, "employee": identity, "company": company,
				"start_date": run.start_date, "end_date": run.end_date, "docstatus": 1,
			}, "payroll_entry")
		if not row.source_payroll_entry:
			frappe.throw(_("Missing source Payroll Entry."))
		entry = frappe.get_doc("Payroll Entry", row.source_payroll_entry, for_update=True)
		entry.check_permission("read")
		from accounting_custom.accounting.salary_freeze import active
		if any(emp == identity for emp, cc in active(entry.name)):
			frappe.throw(_("Release the component holds using Fetch Frozen Salaries before revising this employee."))
		slip = run._existing_salary_slip(identity)
		if not slip or slip.payroll_entry != entry.name or entry.docstatus != 1 or entry.company != company or slip.currency != data.currency:
			frappe.throw(_("Submitted payroll and salary slip must match the company, currency and period."))
		if not slip.journal_entry or frappe.db.get_value("Journal Entry", slip.journal_entry, "docstatus") != 1:
			frappe.throw(_("Salary slip must have a submitted accrual journal."))
		prior = latest(entry.name, identity)
		data.update(payroll_entry=entry.name, salary_slip=slip.name,
			previous_gross=prior.revised_gross if prior else slip.gross_pay,
			previous_deductions=prior.revised_deductions if prior else slip.total_deduction,
			protected=float(money(slip.total_deduction) - sum(money(r.amount) for r in entry.custom_manual_deductions if r.employee == identity)),
			paid=run._paid_amount(entry.name, identity), previous_revision=prior.name if prior else None)
		if prior:
			data.protected = frappe.parse_json(prior.details).get("protected", data.protected)
		if prior and prior.payroll_run != run.name:
			frappe.throw(_("This salary is managed by revision {0}. Use payroll run {1}.").format(prior.name, prior.payroll_run))
		if prior and prior.payment_account:
			data.payment_account = prior.payment_account
		for a in run.allocation_summary:
			if a.payroll_employee == identity and a.company == company:
				data.allocations.append({k:a.get(k) for k in ("component","account","cost_center","amount","salary_revision")})
		data.previous_plan = {key: row.get(key) for key in (
			"gross_salary", "deductions", "net_salary", "previously_paid", "pay_this_run", "deferred_amount", "status"
		)}
		data.drafts = _drafts(entry.name)
		if sum(balances(entry, identity).values()) != money(data.previous_gross) - money(data.previous_deductions) - money(data.paid):
			frappe.throw(_("Salary, accrual and submitted payments do not reconcile. No changes were made."))
	if not data.allocations:
		frappe.throw(_("No salary allocations found for this period."))
	return data


@frappe.whitelist()
def load_employee(payroll_run, employee, company):
	run = _run(payroll_run)
	data = _context(run, employee, company)
	data.sources = _revision_sources(run).get(data.payroll_employee)
	return data


def _revision_sources(run):
	sources = defaultdict(list)
	for r in [*run.manual_deductions, *run.salary_freezes]:
		if r.source_account and r.amount:
			sources[r.payroll_employee].append((r.source_account, r.source_cost_center, r.source_component))
	for r in frappe.get_all(REV, filters={"payroll_run": run.name, "docstatus": 1},
			fields=["payroll_employee", "expense_account", "cost_center", "component",
				"instruction", "previous_deductions", "revised_deductions"]):
		if r.instruction == "Freeze Amount" or r.revised_deductions != r.previous_deductions:
			sources[r.payroll_employee].append((r.expense_account, r.cost_center, r.component))
	return dict(sources)


def _drafts(entry):
	return frappe.db.sql("""select distinct j.name, j.modified, j.posting_date from `tabJournal Entry` j
		join `tabJournal Entry Account` a on a.parent=j.name
		where j.docstatus=0 and j.voucher_type='Bank Entry' and a.reference_type='Payroll Entry'
		and a.reference_name=%s order by j.name for update""", entry, as_dict=True)


def _plan(run, request):
	p = _context(run, request.employee, request.company)
	p.reason = (request.reason or "").strip()
	if not p.reason or len(p.reason) > 500:
		frappe.throw(_("Enter a revision reason of up to 500 characters."))
	p.instruction = request.instruction
	p.due_date = getdate(request.due_date) if request.instruction == "Defer" and request.due_date else None
	p.posting_date = getdate(request.posting_date or today())
	if p.posting_date < getdate(run.start_date) or p.posting_date > getdate(today()):
		frappe.throw(_("Posting date must be between the payroll start date and today."))
	index = int(request.allocation or 0)
	if not 0 <= index < len(p.allocations):
		frappe.throw(_("Invalid salary allocation."))
	a = frappe._dict(p.allocations[index])
	p.update(component=a.component, expense_account=a.account, cost_center=a.cost_center)
	gross, deductions = money(request.gross), money(request.deductions)
	if p.instruction == "Remove":
		if p.added or p.protected or p.previous_deductions or sum(money(a["amount"]) for a in p.allocations) != money(p.previous_gross):
			frappe.throw(_("Removal requires reconciled allocations without deductions. Freeze payment pending review."))
		gross = deductions = money(0)
	if deductions < money(p.protected):
		frappe.throw(_("Advance and statutory deductions cannot be reversed here."))
	delta = gross - money(p.previous_gross)
	if p.instruction != "Remove" and money(a.amount) + delta < 0:
		frappe.throw(_("Salary reduction exceeds the selected allocation."))
	net, release, recovery = calculate(gross, deductions, money(p.paid), p.instruction, p.due_date)
	if p.instruction == "Freeze Amount":
		held = money(request.frozen_amount)
		if p.added or delta or deductions != money(p.previous_deductions):
			frappe.throw(_("Use an existing salary without simultaneous earnings or deduction changes."))
		entry = frappe.get_doc("Payroll Entry", p.payroll_entry)
		if entry.custom_multi_company_payroll_run != run.name:
			frappe.throw(_("Freeze the amount on the original payroll run."))
		remaining = balances(entry, p.payroll_employee).get(p.cost_center, 0)
		component = money(a.amount) - sum(money(r.amount) for r in entry.custom_manual_deductions
			if (r.employee,r.source_account,r.source_cost_center,r.source_component) ==
			(p.payroll_employee,p.expense_account,p.cost_center,p.component))
		if held <= 0 or held > min(component, remaining, net-money(p.paid)):
			frappe.throw(_("The hold must be positive and within the unpaid component and cost center balance."))
		p.frozen_amount = float(held)
		release = net - money(p.paid) - held
	p.update(revised_gross=float(gross), revised_deductions=float(deductions), net_salary=float(net),
		release_amount=float(release), recovery=float(recovery), allocation=index,
		payment_account=request.payment_account or p.payment_account)
	if request.gross in (None, "") or request.deductions in (None, ""):
		frappe.throw(_("Enter revised gross and deductions explicitly."))
	if p.instruction == "Remove":
		p.component = "All earnings"
	if release or p.instruction == "Defer":
		if not isinstance(p.payment_account, str):
			frappe.throw(_("Select a payment account."))
		account = frappe.get_doc("Account", p.payment_account) if p.payment_account else None
		if account:
			account.check_permission("read")
		if not account or account.company != p.company or account.disabled or account.is_group or account.account_type not in ("Bank", "Cash") or account.account_currency != p.currency:
			frappe.throw(_("Select an enabled company Bank or Cash account in payroll currency."))
	if p.drafts and len(p.drafts) > 1:
		frappe.throw(_("Multiple open Bank Entries require reconciliation."))
	p.token = hashlib.sha256(frappe.as_json(p).encode()).hexdigest()
	return p


@frappe.whitelist()
def preview(payroll_run, changes):
	return _plan(_run(payroll_run), frappe._dict(frappe.parse_json(changes)))


def _add_employee(run, p):
	company = next(c for c in run.companies if c.company == p.company)
	entry = frappe.get_doc(dict(doctype="Payroll Entry", custom_multi_company_payroll_run=run.name,
		company=p.company, payroll_payable_account=company.payroll_payable_account, currency=p.currency,
		exchange_rate=1, posting_date=p.posting_date, payroll_frequency=run.payroll_frequency,
		start_date=run.start_date, end_date=run.end_date, cost_center=p.cost_center,
		employees=[{"employee": p.payroll_employee}]))
	entry.flags.revision_employee = p.payroll_employee
	entry.insert()
	entry.submit()
	slip = frappe.get_doc("Salary Slip", {"payroll_entry": entry.name, "employee": p.payroll_employee})
	if money(slip.gross_pay) != money(p.previous_gross) or money(slip.total_deduction) != money(p.previous_deductions):
		frappe.throw(_("HRMS calculated different earnings or deductions. Check the employee profile and attendance."))
	via = frappe.flags.via_payroll_entry
	try:
		frappe.flags.via_payroll_entry = True
		slip.submit()
		entry.make_accrual_jv_entry([slip])
	finally:
		frappe.flags.via_payroll_entry = via
	entry.db_set("salary_slips_submitted", 1)
	p.update(payroll_entry=entry.name, salary_slip=slip.name)
	info = dict(employee=p.employee, employee_name=frappe.db.get_value("Employee", p.employee, "employee_name"),
		payroll_employee=p.payroll_employee, company=p.company)
	for allocation in p.allocations:
		run.append("allocation_summary", dict(allocation, **info))
	run.append("employees", dict(info, source_payroll_entry=entry.name, salary_slip=slip.name))
	company.salary_slip_count = (company.salary_slip_count or 0) + 1
	company.payroll_entry_count = len(run._company_entry_names(p.company, company))
	return entry


def _journal(p, voucher):
	return frappe.get_doc(dict(doctype="Journal Entry", company=p.company, posting_date=p.posting_date,
		voucher_type=voucher, custom_multi_company_payroll_run=p.payroll_run,
		user_remark=f"Payroll revision {p.payroll_run} / {p.payroll_employee}: {p.reason}"))


def _line(journal, account, center, debit, entry=None, employee=None):
	line = journal.append("accounts", dict(account=account, cost_center=center, exchange_rate=1,
		debit_in_account_currency=float(max(debit, 0)), credit_in_account_currency=float(max(-debit, 0))))
	if entry:
		line.update(dict(reference_type="Payroll Entry", reference_name=entry.name,
			party_type="Employee", party=employee))
	return line


def _adjust(entry, p):
	change = money(p.net_salary) - money(p.previous_gross) + money(p.previous_deductions)
	if not change:
		return
	journal = _journal(p, "Journal Entry")
	lines = [(p.expense_account, p.cost_center, change)]
	if p.instruction == "Remove":
		lines = [(a["account"], a["cost_center"], -money(a["amount"])) for a in p.allocations]
	for ledger, center, amount in lines:
		if not amount:
			continue
		account = frappe.get_cached_doc("Account", ledger)
		if account.root_type != "Expense" or account.company != p.company or account.account_currency != p.currency:
			frappe.throw(_("Revision requires a salary expense account in company currency."))
		_line(journal, ledger, center, amount)
		_line(journal, entry.payroll_payable_account, center, -amount, entry, p.payroll_employee)
	journal.insert()
	journal.submit()
	p.adjustment = journal.name


def balances(entry, employee):
	rows = frappe.db.sql("""select a.cost_center, sum(a.credit_in_account_currency-a.debit_in_account_currency)
		from `tabJournal Entry Account` a join `tabJournal Entry` j on j.name=a.parent
		where j.docstatus=1 and a.reference_type='Payroll Entry' and a.reference_name=%s
		and a.party_type='Employee' and a.party=%s and a.account=%s group by a.cost_center order by a.cost_center for update""",
		(entry.name, employee, entry.payroll_payable_account))
	return {center:money(amount) for center, amount in rows}


def _remove_draft_lines(draft, entry, employee):
	# A credit may cover several employees. Deduct only the matching share.
	for row in list(draft.accounts):
		if row.party != employee or row.reference_name != entry.name or row.reference_type != "Payroll Entry":
			continue
		amount = money(row.debit_in_account_currency)
		if row.account != entry.payroll_payable_account or amount <= 0 or row.exchange_rate != 1:
			frappe.throw(_("Cannot isolate the employee's draft payment."))
		credits = [c for c in draft.accounts if c.cost_center == row.cost_center and c.credit_in_account_currency
			and not c.party and c.exchange_rate == 1 and frappe.get_cached_value("Account", c.account, "account_type") in ("Cash", "Bank")]
		total = sum(money(c.credit_in_account_currency) for c in credits)
		# Multiple funding rows are interchangeable only for the same account
		# or when the entire pool belongs to this debit.
		if total < amount or (total != amount and len({c.account for c in credits}) > 1):
			frappe.throw(_("Ambiguous draft bank split. No payment was changed."))
		for credit in credits:
			part = min(amount, money(credit.credit_in_account_currency))
			left = money(credit.credit_in_account_currency) - part
			if left:
				credit.credit_in_account_currency = credit.credit = float(left)
			else:
				draft.remove(credit)
			amount -= part
			if not amount:
				break
		draft.remove(row)


def _bank(entry, p):
	amounts = balances(entry, p.payroll_employee)
	if sum(amounts.values()) != money(p.net_salary) - money(p.paid):
		frappe.throw(_("Payroll payable does not reconcile to the revised salary and submitted payments."))
	if p.frozen_amount:
		amounts[p.cost_center] -= money(p.frozen_amount)
	drafts = _drafts(entry.name)
	if len(drafts) > 1:
		frappe.throw(_("Multiple open Bank Entries require reconciliation."))
	draft = None
	if drafts:
		draft = frappe.get_doc("Journal Entry", drafts[0].name, for_update=True)
		draft.check_permission("write")
		if draft.docstatus or draft.company != p.company or draft.multi_currency:
			frappe.throw(_("The draft changed or uses a different currency."))
		if draft.custom_multi_company_payroll_run and draft.custom_multi_company_payroll_run != p.payroll_run:
			frappe.throw(_("Revise the payroll release that owns the draft Bank Entry."))
		p.previous_draft = draft.name
		p.previous_draft_lines = [dict(account=r.account, cost_center=r.cost_center,
			debit=r.debit_in_account_currency, credit=r.credit_in_account_currency)
			for r in draft.accounts if r.party == p.payroll_employee or not r.party]
		_remove_draft_lines(draft, entry, p.payroll_employee)
	remaining = money(p.release_amount)
	if remaining:
		draft = draft or _journal(p, "Bank Entry")
		if p.adjustment and getdate(draft.posting_date) < getdate(p.posting_date):
			frappe.throw(_("The draft predates the adjustment. Choose a posting date no later than the draft."))
		for center, balance in amounts.items():
			part = min(remaining, balance)
			if part <= 0:
				continue
			_line(draft, entry.payroll_payable_account, center, part, entry, p.payroll_employee)
			credit = next((c for c in draft.accounts if c.account == p.payment_account and c.cost_center == center
				and c.credit_in_account_currency and not c.party), None)
			if credit:
				credit.credit = credit.credit_in_account_currency = float(money(credit.credit_in_account_currency) + part)
			else:
				_line(draft, p.payment_account, center, -part)
			remaining -= part
		if remaining:
			frappe.throw(_("Insufficient payable balance."))
	if draft:
		if draft.accounts:
			draft.save()
			p.bank_draft = draft.name
		else:
			# Frappe cannot retain an empty journal. Never delete a submitted voucher.
			frappe.delete_doc("Journal Entry", draft.name)
	if any(r.employee == p.payroll_employee for r in entry.custom_bank_payment_allocations):
		entry.set("custom_bank_payment_allocations", [r for r in entry.custom_bank_payment_allocations if r.employee != p.payroll_employee])
		entry.flags.ignore_validate_update_after_submit = True
		entry.save()


def _record(run, entry, p, save_run=True):
	row = next(r for r in run.employees if r.payroll_employee == p.payroll_employee and r.company == p.company)
	row.update(dict(gross_salary=p.revised_gross, deductions=p.revised_deductions, net_salary=p.net_salary,
		previously_paid=p.paid, pay_this_run=p.release_amount, deferred_amount=max(0, p.net_salary-p.paid-p.release_amount),
		status="Recovery" if p.recovery else p.instruction))
	if p.frozen_amount:
		row.frozen_amount = p.frozen_amount
		row.deferred_amount = 0
		row.status = "Partially Frozen" if p.release_amount else "Frozen"
		run.append("salary_freezes", dict(employee=p.employee, company=p.company, payroll_employee=p.payroll_employee,
			source_component=p.component, source_cost_center=p.cost_center, source_account=p.expense_account,
			amount=p.frozen_amount, note=p.reason, payroll_entry=entry.name, frozen_at=frappe.utils.now_datetime(),
			frozen_by=frappe.session.user))
	allocations = [r for r in run.allocation_summary if r.payroll_employee == p.payroll_employee and r.company == p.company]
	allocation = allocations[p.allocation]
	allocation.amount = float(money(allocation.amount) + money(p.revised_gross) - money(p.previous_gross))
	if p.instruction == "Remove":
		for item in allocations:
			item.amount = 0
	companies = [c for c in run.companies if c.company == p.company]
	people = [r for r in run.employees if r.company == p.company and r.status != "Remove"]
	if len(companies) > 1:
		# Legacy runs split the same company across several Payroll Entries.
		companies = [c for c in companies if c.payroll_entry == entry.name]
		people = [r for r in people if r.source_payroll_entry == entry.name]
	if len(companies) != 1:
		frappe.throw(_("Cannot identify a unique company row for this Payroll Entry."))
	company = companies[0]
	company.employee_count = len(people)
	company.gross_salary = float(total_gross(people))
	run.flags.ignore_validate_update_after_submit = True
	if save_run:
		run.save()
	log = frappe.new_doc(REV)
	for field in log.meta.fields:
		if field.fieldname in p:
			log.set(field.fieldname, p[field.fieldname])
	log.details = frappe.as_json(p)
	log.flags.from_revision = True
	log.flags.ignore_permissions = True
	log.insert()
	log.submit()
	if not sync_consolidated_payslip(p.employee, run.start_date, run.end_date):
		frappe.throw(_("Unable to reconcile the consolidated payslip. Check currencies."))
	return dict(revision=log.name, bank_draft=p.bank_draft, adjustment=p.adjustment, recovery=p.recovery)


@frappe.whitelist(methods=["POST"])
def apply_revision(payroll_run, changes, token):
	run = _run(payroll_run)
	p = _plan(run, frappe._dict(frappe.parse_json(changes)))
	if not token or token != p.token:
		frappe.throw(_("Payroll or payment details changed. Preview again."))
	return _apply_plan(run, p)


def _apply_plan(run, p, save_run=True):
	entry = _add_employee(run, p) if p.added else frappe.get_doc("Payroll Entry", p.payroll_entry)
	from accounting_custom.accounting.payroll_slip_sync import synchronize
	synchronize(entry, p)
	_adjust(entry, p)
	_bank(entry, p)
	return _record(run, entry, p, save_run=save_run)


@frappe.whitelist()
def batch_defaults(payroll_run):
	run = _run(payroll_run)
	names = [r.salary_slip for r in run.employees if r.salary_slip]
	if not names:
		return dict(sources=_revision_sources(run))
	totals = {r.name: [r.gross_pay, r.total_deduction] for r in frappe.get_all("Salary Slip",
		filters={"name": ["in", names], "docstatus": 1}, fields=["name", "gross_pay", "total_deduction"])}
	for r in frappe.get_all(REV, filters={"salary_slip": ["in", names], "docstatus": 1},
			fields=["salary_slip", "revised_gross", "revised_deductions"], order_by="creation asc"):
		totals[r.salary_slip] = [r.revised_gross, r.revised_deductions]
	return dict(version=str(run.modified), totals=totals, sources=_revision_sources(run))


def _batch_plans(run, changes):
	rows = frappe.parse_json(changes)
	if not isinstance(rows, list) or not rows:
		frappe.throw(_("Select at least one employee."))
	available = {(r.employee, r.company) for r in run.employees}
	plans = []
	for index, row in enumerate(rows, 1):
		if not isinstance(row, dict) or (row.get("employee"), row.get("company")) not in available:
			frappe.throw(_("Row {0}: select an existing employee and company only once.").format(index))
		if row.get("version") and row["version"] != str(run.modified):
			frappe.throw(_("Payroll changed. Reopen Revise Payroll."))
		available.remove((row["employee"], row["company"]))
		try:
			plans.append(_plan(run, frappe._dict(row)))
		except frappe.ValidationError as exc:
			frappe.throw(_("Row {0} ({1}): {2}").format(index, frappe.utils.escape_html(row["employee"]), exc))
	return plans


@frappe.whitelist(methods=["POST"])
def preview_batch(payroll_run, changes):
	return _batch_plans(_run(payroll_run), changes)


@frappe.whitelist(methods=["POST"])
def apply_batch(payroll_run, changes, tokens):
	run = _run(payroll_run)
	# Validate the entire snapshot before any shared draft or run is modified.
	plans = _batch_plans(run, changes)
	if frappe.parse_json(tokens) != [p.token for p in plans]:
		frappe.throw(_("Payroll or payment details changed. Preview again."))
	# Fund the draft first so removing other employees cannot delete it mid-batch.
	results = []
	for plan in sorted(plans, key=lambda p: not p.release_amount):
		results.append(_apply_plan(run, plan, save_run=False))
	run.save()
	return results


def revised_outstanding(entry, rows):
	revisions = frappe.get_all(REV, filters={"payroll_entry": entry.name, "docstatus": 1},
		fields=["payroll_employee", "instruction"], order_by="creation asc")
	if not revisions:
		return rows
	actions = {r.payroll_employee:r.instruction for r in revisions}
	result = [r for r in rows if r.employee not in actions]
	for employee, instruction in actions.items():
		if instruction not in ("Pay Now", "Freeze Amount"):
			continue
		amounts = balances(entry, employee)
		remaining = sum(amounts.values())
		for center, value in amounts.items():
			part = min(remaining, value)
			if part > 0:
				result.append(frappe._dict(employee=employee, cost_center=center, amount=float(part)))
				remaining -= part
	return result


def check_bank_submission(doc, method=None):
	if doc.voucher_type != "Bank Entry":
		return
	grouped = defaultdict(lambda: defaultdict(Decimal))
	for line in doc.accounts:
		if line.reference_type == "Payroll Entry" and line.reference_name and line.party_type == "Employee":
			grouped[(line.reference_name, line.party)][line.cost_center] += Decimal(str(line.debit_in_account_currency or 0))
	for (name, employee), amounts in sorted(grouped.items()):
		entry = frappe.get_doc("Payroll Entry", name, for_update=True)
		from accounting_custom.accounting.salary_freeze import validate_bank
		validate_bank(entry, employee, amounts)
		revision = latest(name, employee)
		if not revision:
			continue
		if revision.instruction not in ("Pay Now", "Freeze Amount") or (revision.adjustment and getdate(doc.posting_date) < getdate(revision.posting_date)):
			frappe.throw(_("Payment is blocked by payroll revision {0}.").format(revision.name))
		open_amounts = balances(entry, employee)
		if any(line.account != entry.payroll_payable_account or line.credit_in_account_currency
			for line in doc.accounts if line.reference_type == "Payroll Entry" and line.reference_name == name and line.party == employee):
			frappe.throw(_("Use the payroll payable debit for revised payments."))
		if sum(amounts.values()) > sum(open_amounts.values()) or any(
			value <= 0 or value > open_amounts.get(cc, 0) for cc, value in amounts.items()
		):
			frappe.throw(_("Payment exceeds the revised salary balance for {0}.").format(employee))


def release_due():
	# Recheck under the same locks as interactive revisions. A later freeze wins.
	for (name,) in frappe.db.sql("""
		select r.name from `tabPayroll Run Revision` r
		where r.docstatus=1 and r.instruction='Defer' and r.due_date<=%s
		and not exists (select 1 from `tabPayroll Run Revision` n
			where n.salary_slip=r.salary_slip and n.docstatus=1 and n.creation>r.creation)
	""", (today(),)):
		frappe.enqueue("accounting_custom.accounting.payroll_revision.release_one", name=name,
			job_id="payroll-release-" + name, deduplicate=True)


def release_one(name):
	log = frappe.get_doc(REV, name)
	run = _run(log.payroll_run)
	frappe.get_doc("Payroll Entry", log.payroll_entry, for_update=True)
	if log.instruction != "Defer" or getdate(log.due_date) > getdate(today()) or latest(log.payroll_entry, log.payroll_employee).name != name:
		return
	changes = dict(employee=log.employee, company=log.company, gross=log.revised_gross,
		deductions=log.revised_deductions, payment_account=log.payment_account, instruction="Pay Now",
		reason=f"Scheduled release of {name}", posting_date=today())
	return apply_revision(run.name, changes, preview(run.name, changes).token)
