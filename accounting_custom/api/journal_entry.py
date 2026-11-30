import frappe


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
