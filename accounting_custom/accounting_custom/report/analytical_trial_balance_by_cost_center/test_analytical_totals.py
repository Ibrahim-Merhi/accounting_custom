from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

import frappe
from openpyxl import load_workbook

from accounting_custom.api.analytical_trial_balance_export import build_workbook
from . import analytical_trial_balance_by_cost_center as report


class TestAnalyticalTotals(TestCase):
	def test_group_and_export(self):
		accounts = [frappe._dict(name=name, parent_account=parent, company="C")
			for name, parent in [("Root", None), ("A", "Root"), ("B", "Root")]]
		centers = [frappe._dict(name=name, label=name) for name in ["General", "Other"]]
		balances = [frappe._dict(account="A", cost_center="General", opening_dr=10,
			opening_cr=2, debit=5, credit=1), frappe._dict(account="B", cost_center="Other",
			opening_dr=0, opening_cr=20, debit=2, credit=3)]
		with patch.object(report, "validate_filters"), patch.object(report, "get_cost_centers", return_value=centers), \
				patch.object(report, "get_balances", return_value=balances), \
				patch.object(frappe, "get_cached_value", return_value="USD"), \
				patch.object(frappe, "get_list", side_effect=[["C"], accounts, ["C"], accounts]):
			for net, expected in [(1, [8, 20, 7, 4, 12, 21]), (0, [10, 22, 7, 4, 17, 26])]:
				columns, rows, *_ = report.execute(dict(company=["C"], show_net_values=net))
				fields = [c["fieldname"] for c in columns]
				for row in [rows[0], rows[-1]]:
					self.assertEqual([row[f] for f in fields[1:7]], expected)
				self.assertEqual(rows[1]["cc_total_debit"], 5)
				data = [fields, [rows[0].get(f) for f in fields]]
				book = load_workbook(BytesIO(build_workbook(data, [15]*len(fields), 0, columns)))
				self.assertEqual(book.active["B1"].value, report._("Total"))
				self.assertEqual(book.active["H1"].value, "General")
				self.assertIn("B1:G1", str(book.active.merged_cells))
