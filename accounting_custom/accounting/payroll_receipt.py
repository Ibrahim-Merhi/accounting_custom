"""Read submitted salary payments for the existing consolidated payslip card."""
from decimal import Decimal

import frappe
from frappe import _


def _selected():
	return set(filter(None, (frappe.form_dict.get("salary_payments") or "").split(",")))


def payslip_recipients(doc):
	selected = _selected()
	selection = frappe.form_dict.get("payslip_employees")
	if selection is not None:
		doc.check_permission("read")
		employees = frappe.parse_json(selection)
		if selected or not isinstance(employees, list) or not employees or not all(isinstance(e, str) for e in employees):
			frappe.throw(_("Invalid payslip selection."))
		ids = set(employees)
		rows = [r for r in doc.employees if r.employee in ids and r.status != "Remove"]
		if {r.employee for r in rows} != ids:
			frappe.throw(_("Invalid payslip selection."))
		return rows
	if not selected:
		return doc.employees
	doc.check_permission("read")
	employees = set()
	for name in selected:
		journal = frappe.get_doc("Journal Entry", name)
		journal.check_permission("read")
		if (journal.docstatus != 1 or journal.voucher_type != "Bank Entry"
				or journal.custom_multi_company_payroll_run != doc.name):
			frappe.throw(_("Select submitted Bank Entries for this payroll run."))
		employees.update((journal.company, a.party) for a in journal.accounts
			if a.reference_type == "Payroll Entry" and a.party_type == "Employee" and a.debit_in_account_currency)
	rows = [r for r in doc.employees if (r.company, r.payroll_employee) in employees]
	if not rows:
		frappe.throw(_("No matching salary payment found."))
	return rows


def _receipt(rows, net, selected):
	if not rows:
		if selected:
			frappe.throw(_("No matching salary payment found."))
		return None
	if selected:
		index = next((i for i, row in enumerate(rows) if row.name in selected), None)
		if index is None:
			frappe.throw(_("No matching salary payment found."))
		rows = rows[:index+1]
	total = sum(Decimal(str(row.amount)) for row in rows)
	balance = Decimal(str(net)).quantize(Decimal("0.01")) - total
	return frappe._dict(current=rows[-1], previous=rows[:-1], total=total, balance=balance)


def _payments(slip):
	if not slip.get("companies"):
		return []
	slip.check_permission("read")
	names = [c.salary_slip for c in slip.companies if c.salary_slip]
	if not names:
		return []
	# Order by actual posting sequence. Draft creation may predate an earlier payment.
	rows = frappe.db.sql("""
		select j.name, j.posting_date, sum(a.debit_in_account_currency-a.credit_in_account_currency) amount,
			coalesce((select min(g.creation) from `tabGL Entry` g
				where g.voucher_type='Journal Entry' and g.voucher_no=j.name and g.is_cancelled=0), j.creation) posted
		from `tabJournal Entry Account` a join `tabJournal Entry` j on j.name=a.parent
		join `tabPayroll Entry` p on p.name=a.reference_name and p.company=j.company
		where j.docstatus=1 and j.voucher_type='Bank Entry' and a.reference_type='Payroll Entry'
			and a.account=p.payroll_payable_account and a.party_type='Employee'
			and exists (select 1 from `tabSalary Slip` s where s.name in %s and s.docstatus=1
				and s.employee=a.party and s.payroll_entry=p.name and s.currency=%s)
		group by j.name, j.posting_date, j.creation having amount>0 order by posted,j.name
	""", (names, slip.currency), as_dict=True)
	return rows


def payslip_payment(slip, journal=None):
	return _receipt(_payments(slip), slip.net_pay, {journal} if journal else _selected())


def payslip_cards(doc):
	raw = frappe.form_dict.get("payslip_cards")
	if raw is None:
		return [(employee, None) for employee in sorted({r.employee for r in payslip_recipients(doc)})]
	doc.check_permission("read")
	allowed = {r.employee for r in doc.employees if r.status != "Remove"}
	cards = frappe.parse_json(raw)
	if not isinstance(cards, list) or not cards or _selected():
		frappe.throw(_("Invalid payslip selection."))
	for pair in cards:
		if (not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(v, str) for v in pair)
				or pair[0] not in allowed or not pair[1]):
			frappe.throw(_("Invalid payslip selection."))
	return cards


@frappe.whitelist()
def payment_choices(payroll_run: str):
	doc = frappe.get_doc("Multi Company Payroll Run", payroll_run)
	doc.check_permission("read")
	employees = {r.employee for r in doc.employees if r.status != "Remove"}
	if not employees:
		return []
	slips = frappe.get_list("Employee Consolidated Payslip", filters={
		"employee": ["in", list(employees)], "start_date": doc.start_date, "end_date": doc.end_date,
	}, fields=["name", "employee", "employee_name", "employee_name_arabic", "net_pay", "currency"],
		order_by="employee_name asc", limit_page_length=0)
	options = []
	for slip in slips:
		balance = Decimal(str(slip.net_pay))
		for payment in _payments(frappe.get_doc("Employee Consolidated Payslip", slip.name)):
			balance -= Decimal(str(payment.amount))
			options.append(dict(**slip, journal=payment.name, date=payment.posting_date,
				amount=payment.amount, balance=max(balance, 0)))
	return options
