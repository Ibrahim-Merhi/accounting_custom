from collections import defaultdict
from uuid import UUID

import frappe
from frappe import _
from frappe.utils import cint, getdate

from erpnext.accounts.report.trial_balance.trial_balance import validate_filters
from erpnext.accounts.report.utils import get_rate_as_at


MEASURES = (
	("opening_dr", "Opening (Dr)"), ("opening_cr", "Opening (Cr)"),
	("debit", "Debit"), ("credit", "Credit"),
	("closing_dr", "Closing (Dr)"), ("closing_cr", "Closing (Cr)"),
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	progress_id = filters.pop("analytical_progress_id", None)
	if progress_id:
		try:
			progress_id = str(UUID(progress_id))
		except (ValueError, TypeError, AttributeError):
			progress_id = None

	def publish_progress(percent):
		if progress_id:
			frappe.publish_realtime(
				f"analytical_trial_balance_progress_{progress_id}", {"percent": percent},
				user=frappe.session.user,
			)

	companies = filters.company
	if isinstance(companies, str):
		companies = frappe.parse_json(companies) if companies.startswith("[") else [companies]
	if not companies:
		frappe.throw(_("Select at least one company."))
	companies = list(dict.fromkeys(companies))
	allowed = frappe.get_list("Company", filters={"name": ["in", companies]}, pluck="name", limit_page_length=0)
	if set(allowed) != set(companies):
		frappe.throw(_("You do not have access to all selected companies."), frappe.PermissionError)
	validate_filters(filters)
	publish_progress(10)
	filters.companies = tuple(companies)
	centers = get_cost_centers(filters)
	publish_progress(25)
	balances = get_balances(filters, centers)
	publish_progress(65)
	active_centers = {row.cost_center for row in balances}
	centers = [center for center in centers if not center.is_group or center.name in active_centers]
	if not filters.cost_center and any(not row.cost_center for row in balances):
		centers.append(frappe._dict(name="", label=_("No Cost Center")))
	columns = [{"fieldname": "account", "label": _("Account"), "fieldtype": "Link", "options": "Account", "width": 340}]
	groups = [("total", _("Total"))]
	groups.extend((index, center.label) for index, center in enumerate(centers))
	for index, title in groups:
		for field, label in MEASURES:
			columns.append({
				"fieldname": f"cc_{index}_{field}", "label": f"{frappe.utils.escape_html(title)} · {_(label)}",
				"fieldtype": "Currency", "options": "currency", "width": 145,
			})
	rows = build_rows(filters, centers, balances)
	publish_progress(90)
	return columns, rows, None, None, None, True


def get_cost_centers(filters):
	conditions = {"company": ["in", filters.companies]}
	if filters.cost_center:
		center = frappe.get_doc("Cost Center", filters.cost_center)
		center.check_permission("read")
		if center.company not in filters.companies:
			frappe.throw(_("The Cost Center must belong to a selected company."))
		conditions.update(company=center.company, lft=[">=", center.lft], rgt=["<=", center.rgt])
	centers = frappe.get_list(
		"Cost Center", filters=conditions, fields=["name", "is_group"],
		order_by="company asc, lft asc", limit_page_length=0,
	)
	# Group centers can carry historical postings. Include those only if they have activity.
	for center in centers:
		center.label = center.name
	return centers


def get_balances(filters, centers):
	values = dict(filters)
	values.update(
		center_names=tuple(center.name for center in centers) or ("",),
		opening_closing=cint(filters.get("with_period_closing_entry_for_opening", 1)),
		current_closing=cint(filters.get("with_period_closing_entry_for_current_period", 1)),
		unclosed_pl=cint(filters.get("show_unclosed_fy_pl_balances")),
		finance_book=filters.finance_book or "",
		default_entries=cint(filters.get("include_default_book_entries", 1)),
		project=filters.project or "",
		include_unassigned=int(not filters.cost_center),
	)
	return frappe.db.sql("""
		select gle.account, coalesce(gle.cost_center, '') cost_center,
			sum(case when is_opening_balance then debit else 0 end) opening_dr,
			sum(case when is_opening_balance then credit else 0 end) opening_cr,
			sum(case when is_period_movement then debit else 0 end) debit,
			sum(case when is_period_movement then credit else 0 end) credit
		from (
			select gle.account, gle.cost_center, gle.debit, gle.credit,
				((gle.posting_date < %(from_date)s or gle.is_opening = 'Yes')
				 and (%(opening_closing)s or gle.voucher_type != 'Period Closing Voucher')
				 and (%(unclosed_pl)s or acc.report_type != 'Profit and Loss'
				      or gle.posting_date >= %(year_start_date)s)) is_opening_balance,
				(gle.posting_date >= %(from_date)s and coalesce(gle.is_opening, 'No') != 'Yes'
				 and (%(current_closing)s or gle.voucher_type != 'Period Closing Voucher')) is_period_movement
			from `tabGL Entry` gle
			join `tabAccount` acc on acc.name = gle.account and acc.company = gle.company
			where gle.company in %(companies)s and gle.is_cancelled = 0
				and gle.posting_date <= %(to_date)s
				and (gle.cost_center in %(center_names)s
				     or (%(include_unassigned)s and coalesce(gle.cost_center, '') = ''))
				and (%(project)s = '' or gle.project = %(project)s)
				and (%(finance_book)s = '' or gle.finance_book = %(finance_book)s
				     or (%(default_entries)s and coalesce(gle.finance_book, '') = ''))
		) gle
		group by gle.account, coalesce(gle.cost_center, '')
	""", values, as_dict=True)


def build_rows(filters, centers, balances):
	names = {center.name: index for index, center in enumerate(centers)}
	accounts = frappe.get_list(
		"Account", filters={"company": ["in", filters.companies]},
		fields=["name", "company", "parent_account"], order_by="company asc, lft asc",
		limit_page_length=0,
	)
	account_by_name = {account.name: account for account in accounts}
	by_account = defaultdict(dict)
	direct_rows = defaultdict(dict)
	for row in balances:
		if row.account in account_by_name and row.cost_center in names:
			amounts = [row.opening_dr, row.opening_cr, row.debit, row.credit]
			if any(amounts):
				by_account[row.account][names[row.cost_center]] = amounts
				direct_rows[row.account][names[row.cost_center]] = tuple(amounts)
	for account in reversed(accounts):
		if account.parent_account not in account_by_name:
			continue
		for index, amounts in by_account[account.name].items():
			parent = by_account[account.parent_account].setdefault(index, [0, 0, 0, 0])
			for position, amount in enumerate(amounts):
				parent[position] += amount

	currencies = {}
	for company in filters.companies:
		base = frappe.get_cached_value("Company", company, "default_currency")
		currency = filters.presentation_currency or base
		rate = get_rate_as_at(filters.to_date, currency, base) if currency != base else 1
		currencies[company] = (currency, rate)
	rows, depths = [], {}
	totals = defaultdict(lambda: defaultdict(float))
	for account in accounts:
		if not by_account[account.name] and not cint(filters.show_zero_values):
			continue
		depths[account.name] = depths.get(account.parent_account, -1) + 1
		currency, rate = currencies[account.company]
		row = {"account": account.name, "parent_account": account.parent_account,
			"indent": depths[account.name], "currency": currency}
		for index, amounts in by_account[account.name].items():
			row.update(balance_cells(index, amounts, rate, filters))
		add_row_totals(row, by_account[account.name])
		# Group accounts include child balances, so total direct postings only.
		for index, amounts in direct_rows[account.name].items():
			for field, amount in balance_cells(index, amounts, rate, filters).items():
				totals[currency][field] += amount
		rows.append(row)
	for currency, amounts in totals.items():
		label = _("Total") if len(totals) == 1 else _("Total ({0})").format(currency)
		if len(totals) == 1:
			for index in range(len(centers)):
				for field, _label in MEASURES:
					amounts.setdefault(f"cc_{index}_{field}", 0)
		add_row_totals(amounts, range(len(centers)))
		rows.append({"account": label, "indent": 0, "is_total": 1, "currency": currency, **amounts})
	return rows


def add_row_totals(row, indices):
	# Sum the displayed sides after per-center netting and currency conversion.
	for field, _label in MEASURES:
		row[f"cc_total_{field}"] = sum(row.get(f"cc_{index}_{field}", 0) for index in indices)


def balance_cells(index, amounts, rate, filters):
	opening_dr, opening_cr, debit, credit = (float(amount) / rate for amount in amounts)
	closing_dr, closing_cr = opening_dr + debit, opening_cr + credit
	if cint(filters.get("show_net_values", 1)):
		opening_dr, opening_cr = net_sides(opening_dr, opening_cr)
		closing_dr, closing_cr = net_sides(closing_dr, closing_cr)
	return {
		f"cc_{index}_{field}": amount
		for (field, _label), amount in zip(
			MEASURES, (opening_dr, opening_cr, debit, credit, closing_dr, closing_cr)
		)
	}


def net_sides(debit, credit):
	balance = debit - credit
	return max(balance, 0), max(-balance, 0)
