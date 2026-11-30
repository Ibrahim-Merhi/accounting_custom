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
	].map((filter) => ({ ...filter, on_change() {} })),
	tree: true,
	name_field: "account",
	parent_field: "parent_account",
	initial_depth: 3,
	onload(report) {
		// Route filters may have started a request before the report's onload hook.
		report.last_ajax?.abort?.();
		report.data = [];
		report.toggle_report(false);
		report.toggle_message(true, __("Set your filters and click Generate Report."));
		if (!report.analytical_manual_refresh_installed) {
			const refresh = report.refresh;
			report.refresh = function (...args) {
				if (this.report_name !== "Analytical Trial Balance by Cost Center" || this.analytical_generate_clicked) {
					return refresh.apply(this, args);
				}
				if (!this.$report.is(":visible")) {
					this.toggle_message(true, __("Set your filters and click Generate Report."));
				}
			};
			report.analytical_manual_refresh_installed = true;
		}
		const label = __("Generate Report");
		if (!report.page.inner_toolbar.find(`button[data-label="${encodeURIComponent(label)}"]`).length) {
			report.page.add_inner_button(label, () => generate_analytical_report(report), null, "primary");
		}
	},
	formatter(value, row, column, data, default_formatter) {
		if (data?.is_total && column.fieldname === "account") {
			return `<strong>${frappe.utils.escape_html(data.account)}</strong>`;
		}
		if (data && column.fieldtype === "Currency" && (value === null || value === undefined || value === "")) {
			return "";
		}
		const formatted = default_formatter(value, row, column, data);
		return data?.is_total ? `<strong>${formatted}</strong>` : formatted;
	},
	after_datatable_render(datatable) {
		datatable.cost_center_heading_observer?.disconnect();
		datatable.header.querySelector(".cost-center-heading-strip")?.remove();
		datatable.analytical_scroll_cleanup?.();
		cache_analytical_row_markup(datatable);
		const cells = [...datatable.header.querySelectorAll(".dt-row-header .dt-cell")];
		if (!cells.length) return;
		const strip = $("<div>", { class: "cost-center-heading-strip", role: "presentation" })
			.css({ display: "flex", width: "max-content" })
			.prependTo(datatable.header);
		const groups = [];
		const boundaries = [];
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
				if (title && groups.some((entry) => entry.title)) {
					const index_class = [...cell.classList].find((name) => /^dt-cell--col-\d+$/.test(name));
					if (index_class) boundaries.push(`.${index_class}`);
				}
				const heading = $("<div>").text(title).css({
					flex: "0 0 auto", boxSizing: "border-box", textAlign: "center", padding: "6px 0",
					fontWeight: 600, background: "var(--control-bg)", border: "1px solid var(--border-color)",
				}).appendTo(strip);
				if (title && groups.some((entry) => entry.title)) {
					heading.addClass("analytical-cost-center-divider");
				}
				group = { title, heading, cells: [] };
				groups.push(group);
			}
			group.cells.push(cell);
		}
		$("<style>").text(boundaries.map((selector) =>
			`.analytical-trial-balance-grid ${selector} { box-shadow: inset var(--analytical-divider-offset) 0 var(--text-muted); }`
		).join("\n")).appendTo(strip);
		const scroll_bar = install_analytical_scrollbar(datatable);
		const sync_widths = () => {
			const widths = groups.map(({ cells }) => cells.reduce((sum, cell) => sum + cell.offsetWidth, 0));
			const table_width = widths.reduce((sum, width) => sum + width, 0);
			groups.forEach(({ heading }, index) => heading.css("width", widths[index]));
			datatable.datatableWrapper.style.setProperty("--analytical-column-width", `${table_width}px`);
			scroll_bar.update();
		};
		datatable.datatableWrapper.classList.add("analytical-trial-balance-grid");
		ensure_analytical_grid_styles();
		sync_widths();
		datatable.cost_center_heading_observer = new ResizeObserver(sync_widths);
		cells.forEach((cell) => datatable.cost_center_heading_observer.observe(cell));
		datatable.cost_center_heading_observer.observe(datatable.bodyScrollable);
	},
};

function install_analytical_scrollbar(datatable) {
	const body = datatable.bodyScrollable;
	const rtl = datatable.options.direction === "rtl";
	const slider = $("<input>", {
		type: "range", min: 0, max: 0, value: 0, dir: rtl ? "rtl" : "ltr",
		"aria-label": __("Scroll cost centers horizontally"),
	}).css({ width: "100%", cursor: "ew-resize" });
	const bar = $("<div>").addClass("analytical-horizontal-scroll")
		.append(slider).insertBefore(datatable.header);
	const sync_position = () => {
		const offset = body.scrollLeft;
		slider.val(Math.abs(offset));
		datatable.header.style.transform = `translateX(${-offset}px)`;
	};
	body.addEventListener("scroll", sync_position, { passive: true });
	let scroll_frame;
	slider.on("input", () => {
		const target = Number(slider.val()) * (rtl ? -1 : 1);
		cancelAnimationFrame(scroll_frame);
		scroll_frame = requestAnimationFrame(() => {
			body.scrollLeft = target;
			sync_position();
		});
	});
	datatable.analytical_scroll_cleanup = () => {
		cancelAnimationFrame(scroll_frame);
		body.removeEventListener("scroll", sync_position);
		bar.remove();
	};
	return {
		update() {
			const max = Math.max(0, body.scrollWidth - body.clientWidth);
			slider.attr("max", max);
			bar.toggle(max > 0);
			sync_position();
		},
	};
}

function cache_analytical_row_markup(datatable) {
	const manager = datatable.rowmanager;
	if (!manager.analytical_uncached_row_html) {
		manager.analytical_uncached_row_html = manager.getRowHTML;
	}
	const cache = new Map();
	manager.getRowHTML = function (row, props) {
		if (props.isHeader || props.isFilter || props.isTotalRow) {
			return this.analytical_uncached_row_html(row, props);
		}
		if (!cache.has(row)) {
			if (cache.size >= 128) cache.delete(cache.keys().next().value);
			cache.set(row, this.analytical_uncached_row_html(row, props));
		}
		return cache.get(row);
	};
}

function ensure_analytical_grid_styles() {
	if (document.getElementById("analytical-trial-balance-grid-styles")) return;
	$("<style>", { id: "analytical-trial-balance-grid-styles" }).text(`
		.analytical-trial-balance-grid {
			width: 100%; max-width: 100%; contain: inline-size;
			--analytical-divider-offset: 3px;
		}
		.analytical-trial-balance-grid[dir="rtl"] { --analytical-divider-offset: -3px; }
		.analytical-trial-balance-grid .analytical-cost-center-divider {
			box-shadow: inset var(--analytical-divider-offset) 0 var(--text-muted);
		}
		.analytical-trial-balance-grid .analytical-horizontal-scroll {
			padding: 5px 14px; background: var(--control-bg);
			border-bottom: 1px solid var(--border-color);
		}
		.analytical-trial-balance-grid .analytical-horizontal-scroll input { display: block; margin: 0; }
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
		report.analytical_generate_clicked = true;
		refresh = report.refresh(true);
	} catch (error) {
		if (error !== "Filter missing") throw error;
		return;
	} finally {
		report.analytical_generate_clicked = false;
	}
	const request = report.last_ajax;
	const started = Date.now();
	const status = $("<div>", { class: "d-flex align-items-center text-muted px-3 py-2", role: "status" })
		.insertAfter(report.page.page_form);
	$("<progress>", { class: "mr-2", "aria-label": __("Generating Report") }).appendTo(status);
	const elapsed = $("<span>").appendTo(status);
	const update_status = () => elapsed.text(__("Generating report… {0}s elapsed", [
		Math.floor((Date.now() - started) / 1000),
	]));
	update_status();
	const timer = setInterval(update_status, 1000);
	const finish = () => {
		clearInterval(timer);
		status.remove();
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
