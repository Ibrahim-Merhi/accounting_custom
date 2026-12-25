import frappe
from frappe import _


def assigned_modes():
	"""No assignment keeps existing access. An empty assignment blocks every mode."""
	user = frappe.session.user
	if user in ("Administrator", "Guest"):
		return None
	assignment = frappe.db.get_value("Mode of Payment Assignment", {"user": user}, "name")
	if not assignment:
		return None
	return set(frappe.get_all(
		"Assigned Payment Mode",
		filters={"parent": assignment, "parenttype": "Mode of Payment Assignment", "parentfield": "payment_modes"},
		pluck="mode_of_payment",
	))


def validate_payment_modes(doc, method=None):
	"""Enforce the same choices as the company picker on custom accounting transactions."""
	modes = assigned_modes()
	if modes is None:
		return
	for row in [doc, *doc.get_all_children()]:
		for key in ("mode_of_payment", "from_mode_of_payment", "to_mode_of_payment"):
			if row.get(key) and row.get(key) not in modes:
				frappe.throw(_("You cannot use an unassigned Mode of Payment."), frappe.PermissionError)
