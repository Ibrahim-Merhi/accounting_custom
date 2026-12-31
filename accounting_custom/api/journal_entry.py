import frappe
from frappe.utils import flt


SOURCE_VOUCHER_TYPES = (
	"Accounting Payment Entry",
	"Accounting Receipt Entry",
	"Donation Entry",
	"Multi Donation",
	"Accounting Currency Exchange",
	"Currency Exchange",
)


@frappe.whitelist()
def get_linked_vouchers(journal_entry: str):
	journal = frappe.get_doc("Journal Entry", journal_entry)
	journal.check_permission("read")
	vouchers = []
	for doctype in SOURCE_VOUCHER_TYPES:
		if not frappe.has_permission(doctype, "read"):
			continue
		names = frappe.get_list(
			doctype, filters={"journal_entry": journal.name},
			pluck="name", order_by="name asc", limit_page_length=0,
		)
		vouchers.extend({"doctype": doctype, "name": name} for name in names)
	return vouchers


@frappe.whitelist()
def get_payroll_net(journal_entry: str):
	"""Read current salary net for the accrual, excluding payments and adjustments."""
	journal = frappe.get_doc("Journal Entry", journal_entry)
	journal.check_permission("read")
	if journal.docstatus != 1 or journal.voucher_type != "Journal Entry":
		return None
	entries = {r.reference_name for r in journal.accounts
		if r.reference_type == "Payroll Entry" and r.reference_name}
	if not entries:
		return None
	# A restricted list of payroll entries would produce a misleading subtotal.
	visible = frappe.get_list("Payroll Entry", filters={
		"name": ["in", sorted(entries)], "company": journal.company, "docstatus": 1,
	}, fields=["name", "payroll_payable_account"], limit_page_length=0) if frappe.has_permission("Payroll Entry", "read") else []
	payable_accounts = {p.name: p.payroll_payable_account for p in visible}
	if set(payable_accounts) != entries:
		return None
	rows = frappe.get_all("Salary Slip", filters={
		"company": journal.company, "payroll_entry": ["in", sorted(entries)], "docstatus": 1,
	}, fields=["payroll_entry", "journal_entry", "currency", "sum(net_pay) as net", "sum(gross_pay) as gross"],
		group_by="payroll_entry, journal_entry, currency", order_by="payroll_entry")
	if not rows or {r.payroll_entry for r in rows} != entries:
		return None
	if any(r.journal_entry != journal.name or not r.currency or r.currency != rows[0].currency
			or r.net is None for r in rows):
		return None
	currency = rows[0].currency
	result = dict(currency=currency, net=flt(sum(r.net for r in rows), 2),
		gross=flt(sum(r.gross for r in rows), 2))
	payable = [a for a in journal.accounts if a.reference_type == "Payroll Entry"
		and a.account == payable_accounts.get(a.reference_name)]
	advances = [a for a in journal.accounts if a.reference_type == "Employee Advance"]
	if not payable or any(a.account_currency != currency for a in payable + advances):
		return result

	def credit(lines):
		return flt(sum(flt(a.credit_in_account_currency) - flt(a.debit_in_account_currency)
			for a in lines), 2)

	result["posted_payable"] = credit(payable)
	# A later revision can change the slips without changing the original accrual.
	if result["posted_payable"] == result["net"]:
		recovered = credit(advances)
		other = flt(result["gross"] - result["net"] - recovered, 2)
		if recovered >= 0 and other >= 0:
			result.update(advances=recovered, other_deductions=other)
	return result
