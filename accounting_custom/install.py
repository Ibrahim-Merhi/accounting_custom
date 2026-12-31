import json

import frappe

from accounting_custom.accounting_custom.doctype.accounting_payment_entry.accounting_payment_entry import (
	backfill_arabic_amounts,
)
from accounting_custom.accounting.cost_center import backfill_arabic_names
from accounting_custom.accounting.branch import backfill_journal_entry_transaction_currency
from accounting_custom.accounting.employee_profile import normalize_payroll_identity_titles
from accounting_custom.setup.custom_fields import ensure_custom_fields
from accounting_custom.setup.journal_voucher import ensure_journal_voucher_print_format
from accounting_custom.setup.metadata import ensure_visible_metadata
from accounting_custom.setup.payroll import ensure_multi_company_payroll_link
from accounting_custom.setup.print_formats import ensure_arabic_voucher_print_formats, ensure_consolidated_payslip_print_format
from accounting_custom.setup.workspace import (
	ensure_accounting_workspace_sections,
	remove_standalone_accounting_program_workspace,
)
from accounting_custom.setup.executive import ensure_group_ceo_experience


PARTY_TYPES = {
	"Employee": "Payable",
	"Supplier": "Payable",
	"Institution": "Payable",
	"Beneficiary": "Payable",
	"Custodies": "Receivable",
}


def after_install():
	setup_accounting_customizations()


def after_migrate():
	setup_accounting_customizations()


def setup_accounting_customizations():
	from accounting_custom.accounting.payroll_slip_sync import ensure_revision_component
	ensure_revision_component()
	ensure_accounting_roles()
	ensure_party_type_permissions()
	ensure_payroll_account_manager_permissions()
	ensure_employee_link_title()
	synchronize_employee_naming_series()
	ensure_custom_fields()
	ensure_cost_center_name_fields()
	ensure_employee_advance_layout()
	backfill_payroll_months()
	ensure_multi_company_payroll_link()
	normalize_payroll_identity_titles()
	ensure_accounting_entry_layouts()
	backfill_arabic_names()
	ensure_party_types()
	ensure_arabic_voucher_print_formats()
	ensure_consolidated_payslip_print_format()
	ensure_journal_voucher_print_format()
	ensure_visible_metadata()
	backfill_arabic_amounts()
	backfill_journal_entry_transaction_currency()
	ensure_accounting_workspace_sections()
	remove_standalone_accounting_program_workspace()
	ensure_group_ceo_experience()


def ensure_cost_center_name_fields():
	# Allow standalone Cost Centers in addition to the company root.
	_set_property("Cost Center", "parent_cost_center", "reqd", 0, "Check")
	_set_property(
		"Cost Center", "parent_cost_center", "mandatory_depends_on",
		"", "Data",
	)
	# Property Setters take precedence over the Custom Field definition.
	for property_name, value, property_type in (
		("read_only", 0, "Check"),
		("read_only_depends_on", "", "Data"),
		("fetch_from", "", "Data"),
	):
		_set_property("Cost Center", "custom_company_name_arabic", property_name, value, property_type)
	frappe.clear_cache(doctype="Cost Center")


def ensure_employee_advance_layout():
	"""Keep the simplified salary-advance form compact and two-column."""
	if not frappe.db.exists("DocType", "Employee Advance"):
		return
	from frappe.custom.doctype.custom_field.custom_field import create_custom_field

	for definition in (
		{
			"fieldname": "custom_repayment_column",
			"label": "",
			"fieldtype": "Column Break",
			"insert_after": "custom_repayment_months",
		},
		{
			"fieldname": "custom_accounting_column",
			"label": "",
			"fieldtype": "Column Break",
			"insert_after": "custom_advance_cost_center",
		},
	):
		if not frappe.get_meta("Employee Advance").has_field(definition["fieldname"]):
			create_custom_field("Employee Advance", {**definition, "module": "Accounting Custom"})
		else:
			frappe.db.set_value(
				"Custom Field", f"Employee Advance-{definition['fieldname']}",
				"label", "", update_modified=False,
			)
	frappe.clear_cache(doctype="Employee Advance")

	preferred_order = [
		"naming_series",
		"section_break_8",
		"custom_employee_profile",
		"company",
		"posting_date",
		"column_break_11",
		"advance_amount",
		"custom_repayment_start_date",
		"custom_salary_installment_section",
		"custom_repayment_months",
		"custom_repayment_column",
		"custom_monthly_installment",
		"section_break_7",
		"advance_account",
		"custom_advance_cost_center",
		"custom_accounting_column",
		"mode_of_payment",
	]
	all_fields = [field.fieldname for field in frappe.get_meta("Employee Advance").fields]
	field_order = preferred_order + [field for field in all_fields if field not in preferred_order]
	_set_property("Employee Advance", None, "field_order", json.dumps(field_order), "Data")
	_set_property("Employee Advance", "section_break_8", "label", "Advance Details", "Data")
	_set_property("Employee Advance", "custom_salary_installment_section", "label", "Repayment Plan", "Data")
	_set_property("Employee Advance", "section_break_7", "label", "Payment & Accounting", "Data")
	frappe.clear_cache(doctype="Employee Advance")


def _set_property(doctype, fieldname, property_name, value, property_type):
	name = f"{doctype}-{fieldname or 'main'}-{property_name}"
	if frappe.db.exists("Property Setter", name):
		frappe.db.set_value(
			"Property Setter", name,
			{"value": value, "property_type": property_type},
			update_modified=False,
		)
		return
	frappe.make_property_setter({
		"doctype": doctype,
		"doctype_or_field": "DocField" if fieldname else "DocType",
		"fieldname": fieldname,
		"property": property_name,
		"property_type": property_type,
		"value": value,
	})


def synchronize_employee_naming_series():
	"""Keep the standard Employee counter ahead of existing master employees."""
	series = "HR-EMP-"
	maximum = frappe.db.sql(
		"""
		select max(cast(substring_index(name, '-', -1) as unsigned))
		from tabEmployee
		where name regexp '^HR-EMP-[0-9]+$'
		"""
	)[0][0] or 0
	if not maximum:
		return
	frappe.db.sql(
		"""
		insert into tabSeries (name, current) values (%s, %s)
		on duplicate key update current = greatest(current, values(current))
		""",
		(series, maximum),
	)


def backfill_payroll_months():
	if not frappe.db.table_exists("Multi Company Payroll Run"):
		return
	months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
	for row in frappe.get_all("Multi Company Payroll Run", filters={"start_date": ["is", "set"]}, fields=["name", "start_date", "payroll_month", "payroll_year"]):
		if row.payroll_month and row.payroll_year:
			continue
		date = frappe.utils.getdate(row.start_date)
		frappe.db.set_value("Multi Company Payroll Run", row.name, {"payroll_month": months[date.month - 1], "payroll_year": date.year}, update_modified=False)


def ensure_party_types():
	for party_type, account_type in PARTY_TYPES.items():
		if not frappe.db.exists("DocType", party_type):
			continue
		if not frappe.db.exists("Party Type", party_type):
			frappe.get_doc(
				{"doctype": "Party Type", "party_type": party_type, "account_type": account_type}
			).insert(ignore_permissions=True)
		elif frappe.db.get_value("Party Type", party_type, "account_type") != account_type:
			frappe.db.set_value("Party Type", party_type, "account_type", account_type)


def ensure_employee_link_title():
	"""Show Employee Name as the Link title while retaining Employee ID as value."""
	property_name = "Employee-main-show_title_field_in_link"
	if frappe.db.exists("Property Setter", property_name):
		frappe.db.set_value(
			"Property Setter", property_name,
			{"value": "1", "property_type": "Check"}, update_modified=False,
		)
	else:
		frappe.make_property_setter({
			"doctype": "Employee",
			"doctype_or_field": "DocType",
			"property": "show_title_field_in_link",
			"property_type": "Check",
			"value": "1",
		})
	frappe.clear_cache(doctype="Employee")


def ensure_accounting_entry_layouts():
	"""Remove legacy Customize Form ordering that overrides app-owned layouts."""
	for doctype in ("Accounting Payment Entry", "Accounting Receipt Entry"):
		frappe.db.delete(
			"Property Setter",
			{"doc_type": doctype, "property": "field_order"},
		)
		frappe.clear_cache(doctype=doctype)


def ensure_party_type_permissions():
	"""Allow accounting administrators to configure Party Types from Desk."""
	from frappe.permissions import add_permission, update_permission_property

	# Party Type records are DocType names. Mark the master as translatable so
	# Link controls display their stored values in the active UI language.
	translated_property = "Party Type-main-translated_doctype"
	if frappe.db.exists("Property Setter", translated_property):
		frappe.db.set_value(
			"Property Setter", translated_property,
			{"value": "1", "property_type": "Check"}, update_modified=False,
		)
	else:
		frappe.make_property_setter({
			"doctype": "Party Type",
			"doctype_or_field": "DocType",
			"property": "translated_doctype",
			"property_type": "Check",
			"value": "1",
		})

	# ERPNext marks Party Type as setup-only (`in_create`), which suppresses the
	# List View Add button even when a role has create permission. This managed
	# override makes it a normal configurable master for accounting users.
	property_setter = "Party Type-main-in_create"
	if frappe.db.exists("Property Setter", property_setter):
		frappe.db.set_value(
			"Property Setter", property_setter, "value", "0", update_modified=False
		)
	else:
		frappe.make_property_setter({
			"doctype": "Party Type",
			"doctype_or_field": "DocType",
			"property": "in_create",
			"property_type": "Check",
			"value": "0",
		})

	for role in ("System Manager", "Accounts Manager", "Accounts User", "Finance Officer", "Treasurer"):
		filters = {"parent": "Party Type", "role": role, "permlevel": 0, "if_owner": 0}
		if not frappe.db.exists("Custom DocPerm", filters):
			add_permission("Party Type", role, 0, "read")
		permissions = ["read", "write", "create", "report", "export"]
		if role in ("System Manager", "Accounts Manager"):
			permissions.append("delete")
		for permission in permissions:
			update_permission_property(
				"Party Type", role, 0, permission, 1, validate=False
			)
	frappe.clear_cache(doctype="Party Type")


def ensure_accounting_roles():
	for role in (
		"Collector", "Treasurer", "Finance Officer", "Association President",
		"HR Coordinator", "Responsible Manager", "Volunteer", "Public Relations", "CEO", "Group CEO",
	):
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role}).insert(ignore_permissions=True)


def ensure_payroll_account_manager_permissions():
	"""Grant Accounts Manager only the payroll rights needed by this workflow."""
	from frappe.permissions import add_permission, update_permission_property

	permissions_by_doctype = {
		"Payroll Entry": ("read", "write", "create", "submit", "report", "export", "print", "email"),
		"Salary Slip": ("read", "report", "export", "print", "email"),
	}
	for doctype, permissions in permissions_by_doctype.items():
		filters = {"parent": doctype, "role": "Accounts Manager", "permlevel": 0, "if_owner": 0}
		if not frappe.db.exists("Custom DocPerm", filters):
			add_permission(doctype, "Accounts Manager", 0, "read")
		for permission in permissions:
			update_permission_property(doctype, "Accounts Manager", 0, permission, 1, validate=False)
		frappe.clear_cache(doctype=doctype)
