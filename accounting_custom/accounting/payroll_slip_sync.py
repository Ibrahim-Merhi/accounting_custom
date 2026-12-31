"""Synchronize managed slips inside the locked payroll revision transaction."""
import frappe
from frappe import _
from frappe.utils import flt

from accounting_custom.accounting.payroll_revision import money

DEDUCTION = "Payroll Revision Deduction"


def ensure_revision_component():
	if not frappe.db.exists("Salary Component", DEDUCTION):
		frappe.get_doc(dict(doctype="Salary Component", salary_component=DEDUCTION,
			type="Deduction", salary_component_abbr="PRD", depends_on_payment_days=0,
			is_tax_applicable=0)).insert(ignore_permissions=True)


def _earnings(slip, change):
	if change.instruction == "Remove":
		for row in slip.earnings:
			row.amount = row.default_amount = 0
		return
	delta = money(change.revised_gross) - money(change.previous_gross)
	if not delta:
		return
	rows = [r for r in slip.earnings if r.salary_component == change.component and not r.additional_salary]
	if len(rows) != 1 or money(rows[0].amount) + delta < 0:
		frappe.throw(_("Cannot reconcile the selected salary component with the salary slip."))
	row = rows[0]
	row.amount = row.default_amount = float(money(row.amount) + delta)


def _deductions(slip, entry, target):
	diff = target - money(slip.get_component_totals("deductions"))
	if not diff:
		return
	rows = [r for r in slip.deductions if r.salary_component == DEDUCTION and not r.additional_salary]
	if diff > 0:
		component = frappe.get_doc("Salary Component", DEDUCTION)
		if component.type != "Deduction" or component.disabled:
			frappe.throw(_("Check the Payroll Revision Deduction component."))
		row = rows[0] if rows else slip.append("deductions", dict(salary_component=DEDUCTION,
			abbr=component.salary_component_abbr, depends_on_payment_days=0))
		row.amount = row.default_amount = float(money(row.amount) + diff)
		return
	manual = {r.additional_salary for r in entry.custom_manual_deductions
		if r.employee == slip.employee and r.additional_salary}
	rows.extend(r for r in slip.deductions if r.additional_salary in manual)
	for row in rows:
		reduction = min(-diff, money(row.amount))
		row.amount = row.default_amount = float(money(row.amount) - reduction)
		diff += reduction
		if not diff:
			return
	frappe.throw(_("Cannot reduce protected salary deductions."))


def synchronize(entry, plan):
	slip = frappe.get_doc("Salary Slip", plan.salary_slip, for_update=True)
	if (slip.docstatus != 1 or slip.payroll_entry != entry.name or slip.employee != plan.payroll_employee
			or slip.company != plan.company or slip.currency != plan.currency or not entry._is_managed_payroll()):
		frappe.throw(_("Only matching submitted managed salary slips can be revised."))
	plan.original_slip = {k: slip.get(k) for k in ("gross_pay", "total_deduction", "net_pay", "modified")}
	for field in ("earnings", "deductions"):
		plan.original_slip[field] = [dict(component=r.salary_component, amount=r.amount,
			default_amount=r.default_amount, additional_salary=r.additional_salary) for r in slip.get(field)]
	# Replay outstanding component changes from before in-place slip synchronization.
	pending = []
	for log in frappe.get_all("Payroll Run Revision", filters={"salary_slip": slip.name, "docstatus": 1},
			fields=["details"], order_by="creation desc"):
		change = frappe._dict(frappe.parse_json(log.details))
		if change.slip_synchronized:
			break
		pending.append(change)
	for change in [*reversed(pending), plan]:
		if money(slip.gross_pay) != money(change.previous_gross) or money(slip.total_deduction) != money(change.previous_deductions):
			frappe.throw(_("Salary slip differs from the revision history."))
		_earnings(slip, change)
		_deductions(slip, entry, money(change.revised_deductions))
		slip.gross_pay = slip.get_component_totals("earnings")
		slip.base_gross_pay = flt(slip.gross_pay * slip.exchange_rate, slip.precision("base_gross_pay"))
		slip.set_net_pay()
		if any(money(slip.get(field)) != money(change[key]) for field, key in (
			("gross_pay", "revised_gross"), ("total_deduction", "revised_deductions"), ("net_pay", "net_salary"))):
			frappe.throw(_("Salary slip totals do not reconcile with the revision."))
	plan.slip_synchronized = True
	if pending or plan.previous_gross != plan.revised_gross or plan.previous_deductions != plan.revised_deductions:
		_refresh_totals(slip)
		_, end = slip.get_year_to_date_period()
		plan.updated_later_slips = []
		for name in frappe.get_all("Salary Slip", filters={
			"employee": slip.employee, "company": slip.company, "docstatus": 1,
			"start_date": [">", slip.end_date], "end_date": ["<=", end],
		}, pluck="name", order_by="start_date"):
			later = frappe.get_doc("Salary Slip", name, for_update=True)
			if later.docstatus == 1 and later.employee == slip.employee and later.company == slip.company:
				_refresh_totals(later)
				plan.updated_later_slips.append(name)


def _refresh_totals(slip):
	# Limit cumulative totals to preceding slips even when revising historical months.
	start, _ = slip.get_year_to_date_period()
	previous = frappe.get_all("Salary Slip", filters={
		"employee": slip.employee, "company": slip.company, "docstatus": 1,
		"start_date": [">=", start], "end_date": ["<", slip.start_date],
	}, fields=["name", "start_date", "gross_pay", "net_pay"])
	month = frappe.utils.get_first_day(slip.start_date)
	slip.year_to_date = slip.net_pay + sum(r.net_pay for r in previous)
	slip.gross_year_to_date = slip.gross_pay + sum(r.gross_pay for r in previous)
	slip.month_to_date = slip.net_pay + sum(r.net_pay for r in previous if r.start_date >= month)
	totals = {}
	if previous:
		for row in frappe.get_all("Salary Detail", filters={
			"parenttype": "Salary Slip", "parent": ["in", [r.name for r in previous]],
		}, fields=["salary_component", "sum(amount) as total"], group_by="salary_component"):
			totals[row.salary_component] = flt(row.total)
	for row in slip.earnings + slip.deductions:
		row.year_to_date = row.amount + totals.get(row.salary_component, 0)
	slip.flags.ignore_validate_update_after_submit = True
	slip.save(ignore_permissions=True)
