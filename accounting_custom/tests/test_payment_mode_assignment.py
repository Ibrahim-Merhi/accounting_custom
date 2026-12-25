from unittest import TestCase
from unittest.mock import patch

import frappe

from accounting_custom.payment_mode_access import validate_payment_modes


class TestPaymentModeAssignment(TestCase):
	def test_saved_audit_is_authoritative(self):
		doc = frappe.new_doc("Mode of Payment Assignment")
		doc.user = "test@example.com"
		doc.append("payment_modes", {"mode_of_payment": "Cash", "assigned_by": "fake"})
		doc.validate()
		self.assertEqual(doc.payment_modes[0].assigned_by, frappe.session.user)
		original = doc.payment_modes[0].assigned_at

		doc._doc_before_save = frappe.get_doc(doc.as_dict())
		doc.payment_modes[0].mode_of_payment = "Bank"
		doc.validate()
		past = doc.past_payment_modes[0]
		self.assertEqual(past.mode_of_payment, "Cash")
		self.assertEqual(past.assigned_at, original)
		self.assertEqual(past.removed_by, frappe.session.user)
		self.assertTrue(past.removed_at)

		doc._doc_before_save = frappe.get_doc(doc.as_dict())
		doc.set("past_payment_modes", [])
		doc.append("payment_modes", {"mode_of_payment": "Cash"})
		doc.validate()
		self.assertEqual(len(doc.past_payment_modes), 1)
		doc.append("payment_modes", {"mode_of_payment": "Cash"})
		with self.assertRaises(frappe.ValidationError):
			doc.validate()

	@patch("accounting_custom.payment_mode_access.assigned_modes")
	def test_child_and_exchange_links(self, assigned):
		payment = frappe.new_doc("Accounting Payment Entry")
		payment.append("custom_accounting_rows_copy", {"mode_of_payment": "Cash"})
		exchange = frappe.new_doc("Accounting Currency Exchange")
		exchange.from_mode_of_payment = "Cash"
		exchange.to_mode_of_payment = "Bank"
		assigned.return_value = None
		validate_payment_modes(exchange)
		assigned.return_value = {"Cash"}
		validate_payment_modes(payment)
		with self.assertRaises(frappe.PermissionError):
			validate_payment_modes(exchange)
		assigned.return_value = set()
		with self.assertRaises(frappe.PermissionError):
			validate_payment_modes(payment)
