from html import unescape
from io import BytesIO
from itertools import groupby

import frappe
from frappe.desk import query_report
from frappe.desk.reportview import clean_params, parse_json
from frappe.desk.utils import provide_binary_file
from frappe.utils import cint
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


REPORT_NAME = "Analytical Trial Balance by Cost Center"


@frappe.whitelist()
def export_query():
	params = frappe._dict(frappe.form_dict)
	if params.report_name != REPORT_NAME or params.file_format_type != "Excel":
		return query_report.export_query()

	clean_params(params)
	parse_json(params)
	frappe.permissions.can_export("Account", raise_exception=True)
	data = frappe._dict(query_report.run(
		REPORT_NAME, params.filters, are_default_filters=False,
	))
	data.filters = params.applied_filters or {}
	include_filters = cint(params.include_filters)
	rows, widths = query_report.build_xlsx_data(
		data, frappe.parse_json(params.visible_idx or "[]"), params.include_indentation,
		include_filters=include_filters,
	)
	header_index = sum(bool(value) for value in data.filters.values()) + 1 if include_filters else 0
	columns = [column for column in data.columns if not column.get("hidden")]
	content = build_workbook(rows, widths, header_index, columns)
	provide_binary_file(REPORT_NAME, "xlsx", content)


def build_workbook(rows, widths, header_index, columns):
	workbook = Workbook()
	sheet = workbook.active
	sheet.title = "Analytical Trial Balance"
	for row in rows[:header_index]:
		append_values(sheet, row)

	group_row = header_index + 1
	group_titles, measures = [], []
	for column in columns:
		label = unescape(column["label"])
		group, separator, measure = label.rpartition(" · ") if column["fieldname"].startswith("cc_") else ("", "", label)
		group_titles.append(group if separator else "")
		measures.append(measure)
	append_values(sheet, group_titles)
	append_values(sheet, measures)

	boundaries = []
	start = 1
	for title, group in groupby(group_titles):
		length = sum(1 for _ in group)
		if title and length > 1:
			sheet.merge_cells(start_row=group_row, start_column=start,
				end_row=group_row, end_column=start + length - 1)
		if title:
			boundaries.append(start)
		start += length

	for row in rows[header_index + 1:]:
		append_values(sheet, row)
	for row in sheet.iter_rows(min_row=group_row, max_row=group_row + 1):
		for cell in row:
			cell.font = Font(bold=True, color="24354B")
			cell.fill = PatternFill("solid", fgColor="EAF0F7")
			cell.alignment = Alignment(horizontal="center", vertical="center")
	for index in boundaries[1:]:
		for column in sheet.iter_cols(min_col=index, max_col=index, min_row=group_row):
			for cell in column:
				cell.border = Border(left=Side(style="medium", color="667990"))
	for index, width in enumerate(widths, 1):
		sheet.column_dimensions[get_column_letter(index)].width = max(14, width)
	sheet.freeze_panes = f"B{group_row + 2}"
	buffer = BytesIO()
	workbook.save(buffer)
	return buffer.getvalue()


def append_values(sheet, values):
	sheet.append([ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value for value in values])
	for cell in sheet[sheet.max_row]:
		if cell.data_type == "f":
			cell.data_type = "s"
