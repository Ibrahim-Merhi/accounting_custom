import frappe
from frappe import _
from frappe.model.document import Document


class PayrollRunRevision(Document):
	def before_insert(self):
		if not self.flags.from_revision:
			frappe.throw(_("Use Revise Payroll on the submitted payroll run."))

	def before_cancel(self):
		frappe.throw(_("Create a correcting revision to preserve the payroll history."))
