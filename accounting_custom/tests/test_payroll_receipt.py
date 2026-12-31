from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from accounting_custom.accounting.payroll_receipt import _receipt, payslip_recipients
from accounting_custom.setup.print_formats import _individual_payslip_html


class TestPaymentReceipt(TestCase):
	def setUp(self):
		self.rows = [frappe._dict(name=str(i), amount=amount, posting_date=f"2027-01-0{i}")
			for i, amount in enumerate([300, 200, 150], 1)]

	def render(self, name, net=650):
		doc = frappe._dict(name="TEST", net_pay=net, gross_pay=net, currency="USD",
			start_date="2026-12-01", end_date="2026-12-31")
		html = _individual_payslip_html().replace("payslip_payment(slip)", "example")
		return frappe.render_template(html, dict(doc=doc, example=_receipt(self.rows, net, {name})))

	def test_first_and_second_reprints(self):
		html = self.render("1")
		self.assertIn("كدفعة جزئية", html)
		self.assertIn("350.00", html)
		self.assertNotIn("02/01/2027", html)
		html = self.render("2")
		for value in ["01/01/2027", "02/01/2027", "300.00", "200.00", "500.00", "150.00"]:
			self.assertIn(value, html)
		self.assertNotIn("03/01/2027", html)

	def test_final_and_full(self):
		html = self.render("3")
		for value in ["01/01/2027", "02/01/2027", "03/01/2027", "كامل راتبي"]:
			self.assertIn(value, html)
		self.assertIn("بقيمة صافي المبلغ المبين", self.render("1", 300))

	def test_unrelated_payment_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			_receipt(self.rows, 650, {"other"})

	def test_selected_consolidated_payslips(self):
		doc = Mock(employees=[frappe._dict(employee=e, status=status) for e, status in
			[("A", "Paid"), ("A", "Paid"), ("B", "Paid"), ("C", "Remove")]])
		with patch.object(frappe, "form_dict", frappe._dict(payslip_employees='["A"]')):
			self.assertEqual(payslip_recipients(doc), doc.employees[:2])
			doc.check_permission.assert_called_once_with("read")
			for invalid in ['["C"]', '["A","foreign"]', '[]']:
				frappe.form_dict.payslip_employees = invalid
				with self.assertRaises(frappe.ValidationError):
					payslip_recipients(doc)
