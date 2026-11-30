frappe.query_reports["Analytical Trial Balance by Cost Center"] = {
	filters: [
		{
			fieldname: "company", label: __("Companies"), fieldtype: "MultiSelectList",
			options: "Company", reqd: 1,
			get_data: (text) => frappe.db.get_link_options("Company", text),
		},
		{
			fieldname: "fiscal_year", label: __("Fiscal Year"), fieldtype: "Link",
			options: "Fiscal Year", reqd: 1, default: erpnext.utils.get_fiscal_year(frappe.datetime.get_today()),
		},
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date" },
		{
			fieldname: "cost_center", label: __("Cost Center"), fieldtype: "Link", options: "Cost Center",
			get_query: () => ({ filters: { company: ["in", frappe.query_report.get_filter_value("company") || []] } }),
		},
		{ fieldname: "project", label: __("Project"), fieldtype: "Link", options: "Project" },
		{ fieldname: "finance_book", label: __("Finance Book"), fieldtype: "Link", options: "Finance Book" },
		{ fieldname: "presentation_currency", label: __("Currency"), fieldtype: "Link", options: "Currency" },
		{ fieldname: "with_period_closing_entry_for_opening", label: __("With Period Closing Entry For Opening Balances"), fieldtype: "Check", default: 1 },
		{ fieldname: "with_period_closing_entry_for_current_period", label: __("Period Closing Entry For Current Period"), fieldtype: "Check", default: 1 },
		{ fieldname: "show_zero_values", label: __("Show zero values"), fieldtype: "Check", default: 0 },
		{ fieldname: "show_unclosed_fy_pl_balances", label: __("Show unclosed fiscal year's P&L balances"), fieldtype: "Check", default: 0 },
		{ fieldname: "include_default_book_entries", label: __("Include Default FB Entries"), fieldtype: "Check", default: 1 },
		{ fieldname: "show_net_values", label: __("Show net values in opening and closing columns"), fieldtype: "Check", default: 1 },
	],
	tree: true,
	name_field: "account",
	parent_field: "parent_account",
	initial_depth: 3,
	onload(report) {
		const label = __("Generate Report");
		if (!report.page.inner_toolbar.find(`button[data-label="${encodeURIComponent(label)}"]`).length) {
			report.page.add_inner_button(label, () => generate_analytical_report(report), null, "primary");
		}
	},
	formatter(value, row, column, data, default_formatter) {
		if (data?.is_total && column.fieldname === "account") {
			return `<strong>${frappe.utils.escape_html(data.account)}</strong>`;
		}
		const formatted = default_formatter(value, row, column, data);
		return data?.is_total ? `<strong>${formatted}</strong>` : formatted;
	},
	after_datatable_render(datatable) {
		datatable.cost_center_heading_observer?.disconnect();
		datatable.header.querySelector(".cost-center-heading-strip")?.remove();
		const cells = [...datatable.header.querySelectorAll(".dt-row-header .dt-cell")];
		if (!cells.length) return;
		const strip = $("<div>", { class: "cost-center-heading-strip", role: "presentation" })
			.css({ display: "flex", width: "max-content" })
			.prependTo(datatable.header);
		const groups = [];
		for (const cell of cells) {
			const label = cell.querySelector(".dt-cell__content");
			const textNode = [...(label?.childNodes || [])].find(
				(node) => node.nodeType === Node.TEXT_NODE && node.nodeValue.includes(" · ")
			);
			const text = textNode?.nodeValue.trim() || "";
			const separator = text.lastIndexOf(" · ");
			const title = separator < 0 ? "" : text.slice(0, separator);
			if (textNode) textNode.nodeValue = text.slice(separator + 3);
			let group = groups.at(-1);
			if (!group || group.title !== title) {
				const heading = $("<div>").text(title).css({
					flex: "0 0 auto", boxSizing: "border-box", textAlign: "center", padding: "6px 0",
					fontWeight: 600, background: "var(--control-bg)", border: "1px solid var(--border-color)",
				}).appendTo(strip);
				group = { title, heading, cells: [] };
				groups.push(group);
			}
			group.cells.push(cell);
		}
		const sync_widths = () => {
			let table_width = 0;
			for (const group of groups) {
				const width = group.cells.reduce((sum, cell) => sum + cell.offsetWidth, 0);
				group.heading.css("width", width);
				table_width += width;
			}
			datatable.datatableWrapper.style.setProperty("--analytical-column-width", `${table_width}px`);
		};
		datatable.datatableWrapper.classList.add("analytical-trial-balance-grid");
		ensure_analytical_grid_styles();
		sync_widths();
		datatable.cost_center_heading_observer = new ResizeObserver(sync_widths);
		cells.forEach((cell) => datatable.cost_center_heading_observer.observe(cell));
	},
};

function ensure_analytical_grid_styles() {
	if (document.getElementById("analytical-trial-balance-grid-styles")) return;
	$("<style>", { id: "analytical-trial-balance-grid-styles" }).text(`
		.analytical-trial-balance-grid { width: 100%; max-width: 100%; contain: inline-size; }
		.analytical-trial-balance-grid .dt-scrollable {
			width: 100% !important;
			max-width: 100%;
			overflow-x: auto !important;
		}
		.analytical-trial-balance-grid .dt-scrollable .dt-row {
			min-width: var(--analytical-column-width, 100%);
		}
	`).appendTo(document.head);
}

function generate_analytical_report(report) {
	if (report.analytical_generation) return report.analytical_generation;
	let refresh;
	try {
		refresh = report.refresh(true);
	} catch (error) {
		if (error !== "Filter missing") throw error;
		return;
	}
	const request = report.last_ajax;
	const started = Date.now();
	let progress_visible = false;
	const timer = setInterval(() => {
		const seconds = (Date.now() - started) / 1000;
		const percent = Math.min(95, Math.round(100 * seconds / (seconds + 4)));
		progress_visible = true;
		frappe.show_progress(__("Generating Report"), percent, 100,
			__("Estimated progress · {0}s elapsed", [Math.floor(seconds)]));
	}, 500);
	const finish = () => {
		clearInterval(timer);
		if (progress_visible) frappe.hide_progress();
		report.analytical_generation = null;
	};
	// The native refresh promise only resolves on a successful response.
	report.analytical_generation = new Promise((resolve) => {
		const complete = () => {
			finish();
			resolve();
		};
		refresh.then(complete, complete);
		request?.fail?.(() => {
			report.hide_loading_screen();
			complete();
		});
	});
	return report.analytical_generation;
}
