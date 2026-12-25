import frappe
from frappe.desk.reportview import get_match_cond

from accounting_custom.payment_mode_access import assigned_modes


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def mode_of_payment_by_company(doctype, txt, searchfield, start, page_len, filters):
	company = (filters or {}).get("company")
	if not company:
		return []
	modes = assigned_modes()
	if modes == set():
		return []
	mode_filter = "and `tabMode of Payment`.name in %(modes)s" if modes else ""
	return frappe.db.sql(
		"""
		select distinct `tabMode of Payment`.name, `tabMode of Payment`.type
		from `tabMode of Payment`
		inner join `tabMode of Payment Account` account
			on account.parent = `tabMode of Payment`.name
			and account.parenttype = 'Mode of Payment'
		where `tabMode of Payment`.enabled = 1
			and account.company = %(company)s
			and ifnull(account.default_account, '') != ''
			and (`tabMode of Payment`.name like %(txt)s or ifnull(`tabMode of Payment`.type, '') like %(txt)s)
			{mode_filter}
			{match_condition}
		order by `tabMode of Payment`.name
		limit %(page_len)s offset %(start)s
		""".format(mode_filter=mode_filter, match_condition=get_match_cond("Mode of Payment")),
		{"company": company, "modes": tuple(modes or ()), "txt": f"%{txt}%", "page_len": page_len, "start": start},
	)
