import json

import frappe


OBSOLETE_WORKSPACE_TARGETS = {
	"Currency Exchange", "Daily Movement", "Daily Movement Other Currency",
}

CUSTOM_REPORTS_SECTION = "Custom Reports"
ACCOUNT_COST_CENTER_REPORT = "Account and Cost Center Report"
ANALYTICAL_TRIAL_BALANCE = "Analytical Trial Balance"
CUSTOM_REPORT_TARGETS = (
	ACCOUNT_COST_CENTER_REPORT, ANALYTICAL_TRIAL_BALANCE, "Analytical Trial Balance by Cost Center",
)


SECTIONS = [
	("Donations and Collectors", [
		("Donation Entry", "DocType"),
		("Multi Donation", "DocType"),
		("Collector Profile", "DocType"),
		("Collector Handover", "DocType"),
	]),
	("Payments and Custodies", [
		("Accounting Payment Entry", "DocType"),
		("Accounting Receipt Entry", "DocType"),
		("Accounting Currency Exchange", "DocType"),
		("Custodies", "DocType"),
		("Party Type", "DocType"),
		("Payment Memo", "DocType"),
	]),
	("Payroll", [
		("Multi Company Payroll Run", "DocType"),
		("Employee Advance", "DocType"),
		("Employee Monthly Adjustment", "DocType"),
		("Employee Salary Profile", "DocType"),
		("Employee Salary Revision", "DocType"),
		("Employee Consolidated Payslip", "DocType"),
		("Payroll Cost Center Allocation", "DocType"),
		("Payroll Review", "DocType"),
		("Employee Salary History", "Report"),
	]),
	("Accounting Setup", [
		("Mode of Payment Assignment", "DocType"),
		("Accounting User Guide", "DocType"),
		("Company Exchange Rate", "DocType"),
		("Institution", "DocType"),
	]),
	("Donation Reports", [
		("Collector Collections", "Report"),
		("Donor Donation History", "Report"),
		("Project Donation Summary", "Report"),
	]),
	("Treasury and Approval Reports", [
		("All Daily Movement", "Report"),
		("Daily Treasury Report", "Report"),
		("Pending Accounting Approvals", "Report"),
		("Open Custodies", "Report"),
	]),
	("Weekly Financial Reports", [
		("Weekly Cost Center Comparison", "Report"),
		("Weekly Cash Bank Comparison", "Report"),
	]),
	("Monthly and Cost Center Reports", [
		("Liquidity Position Report", "Report"),
		("Monthly Cost Center Movement", "Report"),
		("Monthly Cash Bank Balance", "Report"),
		("Balance Sheet by Cost Center", "Report"),
	]),
]


def ensure_accounting_workspace_sections():
	if not frappe.db.exists("Workspace", "Accounting"):
		return

	doc = frappe.get_doc("Workspace", "Accounting")
	if "Treasurer" not in {row.role for row in doc.roles}:
		doc.append("roles", {"role": "Treasurer"})
	content = json.loads(doc.content or "[]")
	content = [item for item in content if not item.get("id", "").startswith("accounting_custom_")]
	has_custom_reports_card = any(
		item.get("type") == "card"
		and item.get("data", {}).get("card_name") == CUSTOM_REPORTS_SECTION
		for item in content
	)
	if not has_custom_reports_card:
		content.append({
			"id": "accounting_custom_custom_reports_card",
			"type": "card",
			"data": {"card_name": CUSTOM_REPORTS_SECTION, "col": 4},
		})
	content.extend([
		{
			"id": "accounting_custom_header",
			"type": "header",
			"data": {"text": '<span class="h4"><b>Accounting Operations and Reports</b></span>', "col": 12},
		}
	])
	for index, (section, _links) in enumerate(SECTIONS, 1):
		content.append({
			"id": f"accounting_custom_card_{index}",
			"type": "card",
			"data": {"card_name": section, "col": 4},
		})
	doc.content = json.dumps(content, separators=(",", ":"))

	section_labels = {section for section, _links in SECTIONS}
	custom_targets = {label for _section, links in SECTIONS for label, _link_type in links}
	existing_links = []
	for row in doc.links:
		if row.type == "Link" and row.link_to in CUSTOM_REPORT_TARGETS:
			continue
		if row.type == "Card Break" and row.label in section_labels:
			continue
		if row.type == "Link" and (
			row.link_to in custom_targets or row.link_to in OBSOLETE_WORKSPACE_TARGETS
		):
			continue
		existing_links.append(row.as_dict())

	existing_links = _insert_custom_report_links(existing_links)
	doc.set("links", existing_links)

	for section, links in SECTIONS:
		doc.append("links", {"type": "Card Break", "label": section})
		for label, link_type in links:
			doc.append("links", {
				"type": "Link", "label": label, "link_type": link_type,
				"link_to": label, "is_query_report": 1 if link_type == "Report" else 0,
			})
	for index, row in enumerate(doc.links, 1):
		row.idx = index

	doc.flags.ignore_permissions = True
	# Standard workspaces can retain links to DocTypes removed by another app.
	# Those unrelated legacy links must not block this additive workspace overlay.
	doc.flags.ignore_links = True
	developer_mode = frappe.conf.developer_mode
	try:
		# This is a database overlay owned by accounting_custom. Do not export the
		# modified standard workspace into ERPNext when the site is in developer mode.
		frappe.conf.developer_mode = 0
		doc.save()
	finally:
		frappe.conf.developer_mode = developer_mode
	frappe.clear_cache(doctype="Workspace")


def _insert_custom_report_links(existing_links):
	custom_reports_index = next(
		(
			index for index, row in enumerate(existing_links)
			if row.get("type") == "Card Break" and row.get("label") == CUSTOM_REPORTS_SECTION
		),
		None,
	)
	if custom_reports_index is None:
		existing_links.append({"type": "Card Break", "label": CUSTOM_REPORTS_SECTION})
		custom_reports_index = len(existing_links) - 1

	report_links = [
		{
			"type": "Link", "label": report, "link_type": "Report",
			"link_to": report, "is_query_report": 1,
		}
		for report in CUSTOM_REPORT_TARGETS
	]
	existing_links[custom_reports_index + 1:custom_reports_index + 1] = report_links
	return existing_links


def remove_standalone_accounting_program_workspace():
	if not frappe.db.exists("Workspace", "Accounting Program"):
		return
	developer_mode = frappe.conf.developer_mode
	try:
		frappe.conf.developer_mode = 0
		frappe.delete_doc("Workspace", "Accounting Program", ignore_permissions=True, force=True)
	finally:
		frappe.conf.developer_mode = developer_mode
	frappe.clear_cache(doctype="Workspace")
