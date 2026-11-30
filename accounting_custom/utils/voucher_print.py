import frappe
from frappe import _
from frappe.utils import flt

from accounting_custom.utils.arabic_amount import arabic_amount_in_words
from accounting_custom.utils.hijri import format_hijri_date


def payment_receipts(doc):
	groups = {}
	for row in doc.custom_accounting_rows_copy:
		key = (row.party_type, row.party) if row.party else (None, None)
		groups.setdefault(key, []).append(row)

	receipts = []
	for rows in groups.values():
		totals = {}
		for row in rows:
			if row.currency:
				totals[row.currency] = totals.get(row.currency, 0) + flt(row.amount)
		receipt = frappe._dict(doc.as_dict())
		receipt.custom_accounting_rows_copy = rows
		receipt.currency_totals = [
			{"currency": currency, "total_debit": amount} for currency, amount in totals.items()
		]
		receipt.custom_amount_in_words_arabic = "\n".join(
			arabic_amount_in_words(amount, currency) for currency, amount in totals.items()
		)
		receipts.append(receipt)
	return receipts


def multi_donation_receipts(doc):
	selected = frappe.form_dict.get("donation_rows")
	rows = doc.donations
	if selected is not None:
		names = set(selected.split(","))
		rows = [row for row in rows if row.name in names]
		if not rows or {row.name for row in rows} != names:
			frappe.throw(_("Select valid donation rows from this document."))
	receipts = []
	for row in rows:
		receipt = frappe._dict(doc.as_dict())
		receipt.name = f"{doc.name}/{row.idx}"
		receipt.donor = row.donor
		receipt.donor_name = row.donor_name
		receipt.is_anonymous_male = False
		receipt.is_anonymous_female = False
		receipt.payments = [row]
		receipt.custom_hijri_date = doc.get("custom_hijri_date") or format_hijri_date(doc.posting_date)
		receipt.custom_amount_in_words_arabic = arabic_amount_in_words(row.donation_amount, row.currency)
		receipts.append(receipt)
	return receipts
