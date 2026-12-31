from contextlib import ExitStack
from unittest import TestCase
from unittest.mock import patch

import frappe

from accounting_custom.api.journal_entry import get_payroll_net


class TestJournalPayrollNet(TestCase):
	def setUp(self):
		stack = ExitStack()
		self.addCleanup(stack.close)
		self.journal = frappe._dict(name="JE", company="Itihad", docstatus=1,
			voucher_type="Journal Entry", total_credit=35520, total_debit=35520,
			accounts=[
				frappe._dict(reference_type="Payroll Entry", reference_name="PE", account="Payable",
					account_currency="USD", credit_in_account_currency=35400),
				frappe._dict(reference_type="Payroll Entry", reference_name="PE", account="Payable",
					account_currency="USD", debit_in_account_currency=100),
				frappe._dict(reference_type="Employee Advance", account_currency="USD",
					credit_in_account_currency=100),
			])
		self.doc = stack.enter_context(patch.object(frappe, "get_doc"))
		self.doc.return_value.configure_mock(**self.journal)
		stack.enter_context(patch.object(frappe, "has_permission", return_value=True))
		self.entries = stack.enter_context(patch.object(frappe, "get_list", return_value=[frappe._dict(name="PE", payroll_payable_account="Payable")]))
		self.slips = stack.enter_context(patch.object(frappe, "get_all", return_value=[
			frappe._dict(payroll_entry="PE", journal_entry="JE", currency="USD", gross=35420, net=35300)]))

	def test_net_separate_from_turnover(self):
		self.assertEqual(get_payroll_net("JE"), {"currency": "USD", "net": 35300,
			"posted_payable": 35300, "gross": 35420, "advances": 100, "other_deductions": 20})
		self.doc.return_value.check_permission.assert_called_once_with("read")
		self.assertEqual(self.slips.call_args.kwargs["filters"]["payroll_entry"], ["in", ["PE"]])
		self.assertIn("sum(net_pay) as net", self.slips.call_args.kwargs["fields"])
		self.doc.return_value.save.assert_not_called()

	def test_no_payment_or_adjustment_subtotal(self):
		self.doc.return_value.voucher_type = "Bank Entry"
		self.assertIsNone(get_payroll_net("JE"))
		self.doc.return_value.voucher_type = "Journal Entry"
		self.slips.return_value[0].journal_entry = "Original"
		self.assertIsNone(get_payroll_net("JE"))

	def test_no_restricted_total(self):
		self.entries.return_value = []
		self.assertIsNone(get_payroll_net("JE"))
		self.slips.assert_not_called()

	def test_revised_slips_do_not_change_original_journal_payable(self):
		self.slips.return_value[0].net = 35200
		result = get_payroll_net("JE")
		self.assertEqual((result["net"], result["posted_payable"]), (35200, 35300))
		self.assertNotIn("other_deductions", result)
