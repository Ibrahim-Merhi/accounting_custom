import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime, today


class ModeofPaymentAssignment(Document):
	def validate(self):
		old = self.get_doc_before_save()
		if old and self.user != old.user:
			frappe.throw(_("The assigned user cannot be changed."))
		if self.user in ("Administrator", "Guest"):
			frappe.throw(_("Select a regular user."))

		self.date = old.date if old else today()
		previous = {r.mode_of_payment: r for r in old.payment_modes} if old else {}
		# Reconstruct history from persisted records, never from the submitted grid.
		self.set("past_payment_modes", [r.as_dict() for r in old.past_payment_modes] if old else [])
		stamp = now_datetime()
		actor = frappe.session.user
		seen = set()
		for row in self.payment_modes:
			mode = row.mode_of_payment
			if not mode or mode in seen:
				frappe.throw(_("Row {0}: Select a unique Mode of Payment.").format(row.idx))
			seen.add(mode)
			prior = previous.pop(mode, None)
			row.assigned_at = prior.assigned_at if prior else stamp
			row.assigned_by = prior.assigned_by if prior else actor

		for mode, prior in previous.items():
			self.append("past_payment_modes", {
				"mode_of_payment": mode,
				"assigned_at": prior.assigned_at,
				"assigned_by": prior.assigned_by,
				"removed_at": stamp,
				"removed_by": actor,
			})

	def on_trash(self):
		frappe.throw(_("Payment assignments cannot be deleted. Remove individual modes instead."))
