frappe.ui.form.on("Multi Company Payroll Run", {
	setup(frm) {
		enable_employee_grid_search(frm);
		frm.set_query("payroll_payable_account", "companies", (_doc, cdt, cdn) => ({filters:{company:locals[cdt][cdn].company,is_group:0,disabled:0,account_type:"Payable"}}));
		for (const table of ["manual_deductions", "salary_freezes"]) {
			frm.set_query("employee", table, () => ({filters:{name:["in",(frm.doc.employees||[]).map(r=>r.employee)]}}));
			frm.set_query("company", table, (_doc, cdt, cdn) => {
				const employee = locals[cdt][cdn].employee;
				const companies = get_employee_companies(frm, employee);
				return {filters:{name:["in",companies]}};
			});
			frm.set_query("source_account", table, (_doc, cdt, cdn) => ({filters:{name:["in",get_source_allocations(frm, locals[cdt][cdn]).map(r=>r.account)]}}));
			frm.set_query("source_cost_center", table, (_doc, cdt, cdn) => ({filters:{name:["in",get_source_allocations(frm, locals[cdt][cdn]).filter(r=>!locals[cdt][cdn].source_account || r.account===locals[cdt][cdn].source_account).map(r=>r.cost_center)]}}));
		}
		frm.set_query("salary_component", "manual_deductions", () => ({filters:{type:"Deduction",disabled:0}}));
	},
	refresh(frm) {
		enable_employee_grid_search(frm);
		render_company_summary(frm);
		if (!frm.is_new() && frm.doc.employees?.length) {
			const salary_register_button = frm.add_custom_button(__("Payroll Salary Register"), () => {
				frappe.set_route("query-report", "Payroll Salary Register", {
					payroll_run: frm.doc.name,
				});
			});
			salary_register_button
				.removeClass("btn-default btn-primary")
				.addClass("btn-success")
				.css({"background-color": "#22a559", "border-color": "#198b49", color: "#fff", "font-weight": 600});
		}
		if (!frm.is_new() && frm.doc.docstatus===0 && !frm.doc.companies?.some(r=>r.payroll_entry)) {
			frm.add_custom_button(__("Get Employees"), () => frm.call({doc:frm.doc,method:"get_employees",freeze:true,freeze_message:__("Loading employees and salary allocations...")}).then(()=>frm.reload_doc()));
		}
		if (frm.doc.docstatus===1) {
			if (frm.doc.status === "Completed" && ["Accounts Manager", "System Manager"].some(role => frappe.user_roles.includes(role))) {
				frm.add_custom_button(__("Fetch Frozen Salaries"), () => fetch_frozen_salaries(frm), __("Actions"));
				frm.add_custom_button(__("Revise Payroll"), () => open_payroll_revision(frm), __("Actions"));
				frm.add_custom_button(__("Revision History"), () =>
					frappe.set_route("List", "Payroll Run Revision", {payroll_run: frm.doc.name}), __("Actions"));
			}
			frm.add_custom_button(__("Rebuild Accounting & Payments"), () => {
				frappe.confirm(
					__("This will replace draft payroll Journal Entries and regenerate payment allocations. Continue?"),
					() => {
						frappe.show_alert({message: __("Payroll rebuild started..."), indicator: "blue"}, 5);
						return frm.call({
						doc: frm.doc,
						method: "rebuild_accounting_and_payments",
						freeze: true,
						freeze_message: __("Rebuilding payroll accounting and payment allocations..."),
					}).then(async (response) => {
						const result = response.message || {};
						const rebuilt = (result.rebuilt_entries || []).join(", ") || __("None");
						const skipped = (result.skipped_entries || []).map((row) =>
							`${frappe.utils.escape_html(row.payroll_entry)}: ${frappe.utils.escape_html(row.reason)}`
						).join("<br>");
						await frm.reload_doc();
						frappe.msgprint({
							title: __("Rebuild Completed"),
							indicator: "green",
							message: `<p>${__("Payroll accounting and payment allocations were rebuilt successfully.")}</p><strong>${__("Rebuilt Payroll Entries")}:</strong> ${frappe.utils.escape_html(rebuilt)}${skipped ? `<br><br><strong>${__("Skipped Submitted Entries")}:</strong><br>${skipped}` : ""}`,
						});
					}).catch((error) => {
						frappe.msgprint({
							title: __("Rebuild Failed"),
							indicator: "red",
							message: frappe.utils.escape_html(error?.message || __("The server rejected the payroll rebuild. Check the Error Log for details.")),
						});
					});
					},
				);
			}, __("Actions"));
			if (frm.doc.status === "Processing") {
				frm.dashboard.set_headline_alert(__("Large payroll is processing in the background. Refresh to see its progress."), "blue");
				frm.add_custom_button(__("Refresh Status"), () => frm.reload_doc()).addClass("btn-primary");
			} else if (frm.doc.status === "Failed") {
				frm.dashboard.set_headline_alert(__("Payroll processing failed. Review the linked Payroll Entry and Error Log."), "red");
			} else {
				frm.add_custom_button(__("Select Payslips to Print"), () => select_payslips(frm), __("Print Payslips"));
				frm.add_custom_button(__("1 per A4"), () => print_payslips(frm, "Payroll Payslips - 1 per A4"), __("Print Payslips"));
				frm.add_custom_button(__("4 per A4"), () => print_payslips(frm, "Payroll Payslips - 4 per A4"), __("Print Payslips"));
				frm.add_custom_button(__("6 per A4"), () => print_payslips(frm, "Payroll Payslips - 6 per A4"), __("Print Payslips"));
				frm.dashboard.set_headline_alert(__("Payroll completed. Check Company Payments for Bank Entries. Submit drafts only when payment is confirmed."), "green");
				frm.add_custom_button(__("Company Payments"), () => show_company_payroll_entries(frm)).addClass("btn-primary");
			}
		}
	},
	onload(frm) {
		if (frm.is_new()) {
			frm.set_value("payroll_month", moment().format("MMMM"));
			frm.set_value("payroll_year", moment().year());
		}
	},
	manual_deductions_add(frm) { setTimeout(()=>frm.refresh_field("manual_deductions"),0); },
});


function enable_employee_grid_search(frm) {
	["employees", "allocation_summary"].forEach((fieldname) => {
		const grid = frm.fields_dict[fieldname]?.grid;
		if (!grid || grid.__employee_name_search_enabled) return;

		grid.__employee_name_search_enabled = true;
		grid.get_filtered_data = function () {
			let rows = this.frm ? this.frm.doc[this.df.fieldname] : this.df.data;
			if (!rows) return rows;

			for (const filter_field in this.filter) {
				const {df, value} = this.filter[filter_field];
				const search_value = String(value || "").toLocaleLowerCase();
				rows = rows.filter((row) => {
					if (filter_field !== "employee") {
						return this.get_data_based_on_fieldtype(df, row, search_value);
					}

					return [row.employee, row.employee_name, row.payroll_employee].some((candidate) =>
						String(candidate || "").toLocaleLowerCase().includes(search_value)
					);
				});
			}

			return rows;
		};
	});
}

function payroll_entries(frm) {
	const entries = new Map();
	(frm.doc.employees || []).forEach((row) => {
		if (row.source_payroll_entry) entries.set(row.source_payroll_entry, {payroll_entry: row.source_payroll_entry, company: row.company, status: row.status});
	});
	(frm.doc.companies || []).forEach((row) => {
		if (row.payroll_entry) entries.set(row.payroll_entry, {payroll_entry: row.payroll_entry, company: row.company, status: row.status});
	});
	return [...entries.values()];
}

async function company_processing_steps(frm) {
	const entries = payroll_entries(frm);
	if (!entries.length) return [];
	const settlement = await frappe.xcall("accounting_custom.accounting.payroll_payment_status.company_status", {
		payroll_run: frm.doc.name,
	});
	const metadata = await frappe.db.get_list("Payroll Entry", {
		filters: {name: ["in", entries.map((row) => row.payroll_entry)]},
		fields: ["name", "creation", "company", "custom_multi_company_payroll_run", "custom_payment_payroll_run", "docstatus", "salary_slips_submitted"],
		limit: entries.length,
	});
	const details = new Map(metadata.map((row) => [row.name, row]));
	const journals = await frappe.db.get_list("Journal Entry", {
		filters: {custom_multi_company_payroll_run: frm.doc.name, voucher_type: "Bank Entry", docstatus: ["<", 2]},
		fields: ["name", "company", "docstatus", "posting_date"], order_by: "creation desc, name desc", limit: 0,
	});
	const bank_by_company = new Map();
	journals.forEach((journal) => {
		const existing = bank_by_company.get(journal.company);
		if (!existing || journal.docstatus < existing.docstatus) bank_by_company.set(journal.company, journal);
	});
	details.forEach((detail) => { detail.bank_entry = bank_by_company.get(detail.company); });
	const companies = new Map();
	entries.forEach((entry) => {
		const detail = details.get(entry.payroll_entry) || {};
		const company = detail.company || entry.company;
		if (!companies.has(company)) companies.set(company, {company, entries: []});
		companies.get(company).entries.push({...entry, ...detail, payroll_entry: entry.payroll_entry});
	});
	return [...companies.values()].map((group) => {
		const current = group.entries.find((entry) => entry.custom_multi_company_payroll_run === frm.doc.name)
			|| group.entries.find((entry) => entry.custom_payment_payroll_run === frm.doc.name)
			|| group.entries[0];
		const payroll = group.entries.filter(e => e.docstatus !== 2)
			.sort((a,b) => (b.creation || "").localeCompare(a.creation || "") || b.payroll_entry.localeCompare(a.payroll_entry))
			.map(e => ({name:e.payroll_entry, docstatus:e.docstatus, date:e.creation?.slice(0,10)}));
		const banks = journals.filter(j => j.company === group.company);
		return {...group, current, payroll, banks, settlement: settlement[group.company], prior_entries: group.entries.filter((entry) => entry.payroll_entry !== current.payroll_entry)};
	});
}

function payroll_step_status(step) {
	const entry = step.current;
	const stats = step.settlement;
	const bank = entry.bank_entry;
	const target = bank
		? {doctype: "Journal Entry", name: bank.name, action: bank.docstatus ? __("View Bank Entry") : __("Open Bank Entry")}
		: {doctype: "Payroll Entry", name: entry.payroll_entry, action: __("Open Payroll Entry")};
	const draft = stats?.draft || bank?.docstatus === 0;
	if (stats && (stats.unpaid || stats.recovery || stats.missing || draft)) {
		const labels = [];
		if (draft) labels.push(__("Bank Entry Draft"));
		if (stats.unpaid) labels.push((stats.paid ? __("Partially Paid") + " · " + __("Unpaid") : __("Unpaid")) + " (" + stats.unpaid + ")");
		if (stats.frozen) labels.push(__("Frozen") + " (" + stats.frozen + ")");
		if (stats.deferred) labels.push(__("Deferred") + " (" + stats.deferred + ")");
		if (stats.recovery) labels.push(__("Recovery") + " (" + stats.recovery + ")");
		if (stats.missing) labels.push(__("Salary Slips Pending") + " (" + stats.missing + ")");
		return {...target, color: "orange", label: labels.join(" · ")};
	}
	if (stats && !stats.paid) return {...target, label: __("No Payment Due"), color: "blue"};
	if (stats?.paid) return {...target, label: __("Payment Completed"), color: "green"};
	if (draft) return {...target, label: __("Bank Entry Draft"), color: "orange"};
	if (entry.docstatus === 0) return {label: __("Payroll Entry Draft"), color: "orange", doctype: "Payroll Entry", name: entry.payroll_entry, action: __("Open Payroll Entry")};
	if (!entry.salary_slips_submitted) return {label: __("Salary Slips Pending"), color: "orange", doctype: "Payroll Entry", name: entry.payroll_entry, action: __("Open Payroll Entry")};
	return {label: __("Bank Entry Pending"), color: "blue", doctype: "Payroll Entry", name: entry.payroll_entry, action: __("Create Bank Entry")};
}

// Load with the form so Desk's cached global stylesheet cannot leave payroll controls unstyled.
function ensure_payroll_styles() {
	if (document.getElementById("mcpr-table-styles")) return;
	const style = document.createElement("style");
	style.id = "mcpr-table-styles";
	style.textContent = `
.mp-scroll {
	overflow: auto;
	border: 1px solid var(--border-color, #dce2e8);
	border-radius: 10px;
	scrollbar-width: thin;
	scrollbar-color: var(--gray-400, #98a2b3) transparent;
}
.mcpr-table {
	width: 100%;
	border-spacing: 0;
	border-collapse: separate;
	font-size: 13px;
	color: var(--text-color, #273443);
	line-height: 1.4;
}
.mcpr-table :is(th,td) {
	padding: 12px 9px;
	text-align: start;
	vertical-align: middle;
	background: var(--card-bg, white);
}
.mcpr-table th {
	position: sticky;
	top: 0;
	z-index: 2;
	background: var(--control-bg, #f4f6f8);
	color: var(--text-muted, #526273);
	font-size: 12px;
	font-weight: 600;
	white-space: nowrap;
}
.mcpr-table td { border-top: 1px solid var(--border-color, #e5e9ee); }
.mcpr-table tr:hover td { background: var(--subtle-fg, #f8fafc); }
.mcpr-table .mp-num {
	text-align: right;
	white-space: nowrap;
	font-variant-numeric: tabular-nums;
}
.mcpr-table td.mp-num { direction: ltr; }
.mcpr-table .mp-emphasis { font-weight: 600; }
.mcpr-table .mp-company { min-width: 190px; }
.mcpr-table .mp-name { min-width: 225px; }
.mcpr-table small,.mcpr-balances small {
	display: block;
	margin-top: 3px;
	font-size: 11.5px;
	color: var(--text-muted, #637184);
}
.mcpr-table a,.mcpr-table .mp-balance {
	color: var(--blue-600,#1766ae);
	white-space: nowrap;
	font-weight: 500;
}
.mcpr-table .mp-balance {
	background: transparent;
	border: 0;
	border-radius: 6px;
	padding: 0;
	font: inherit;
	cursor: pointer;
}
.mcpr-table .mp-balance:hover,.mcpr-table a:hover { text-decoration: underline; }
.mcpr-table .mp-badge {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	padding: 4px 9px;
	border-radius: 6px;
	font-size: 12px;
	font-weight: 500;
	white-space: nowrap;
}
.mp-badge::before { content:""; height:6px; width:6px; border-radius:50%; background:currentColor; }
.mp-badge.mp-green { color:#106346; background:#def6ec; }
.mp-badge.mp-orange { color:#954605; background:#fff0d9; }
.mp-badge.mp-blue { color:#1d5594; background:#e2efff; }
.mp-badge.mp-gray { color:#485566; background:#edf0f4; }
.modal-dialog.mcpr-payment-dialog {
	width: calc(100% - 32px);
	max-width: 1420px;
	margin: 12px auto;
}
.mcpr-payment-dialog .modal-footer { display:flex; align-items:center; flex-wrap:wrap; gap:8px; }
.mcpr-payment-dialog .mp-selection { margin-inline-end:auto; font-variant-numeric:tabular-nums; font-size:14px; }
.mcpr-payment-dialog .modal-body { overflow:visible; max-height:none; }
.mcpr-balances .mp-scroll { max-height: clamp(155px, calc(100dvh - 365px), 60vh); }
.mcpr-balances .mp-overview {
	display:flex;
	align-items:center;
	flex-wrap:wrap;
	gap:12px 30px;
}
.mp-overview > div:last-child:nth-child(3) { margin-inline-start:auto; text-align:end; }
.mp-overview strong { display:inline-block; font-size:20px; font-variant-numeric:tabular-nums; }
.mp-overview small { font-size:12px; margin:0 0 2px; }
.mcpr-balances .mp-tools { margin:14px 0 10px; display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
.mp-tools .mp-search { width: min(270px,100%); }
.mp-tools .mp-count,.mp-empty,.mp-notice { font-size:12px; color:var(--text-muted,#526273); }
.mp-tools .mp-clear { margin-inline-start:auto; }
.mcpr-balances .mp-notice { margin-top:10px; line-height:1.5; }
.mcpr-balances .mp-empty { padding:24px; text-align:center; }
.mcpr-table .mp-check { width:34px; text-align:center; padding-inline-end:0; }
.mcpr-table .mp-check input { margin:0; cursor:pointer; }
.mcpr-table .mp-selected td { background:var(--blue-50,#f0f7ff); }
.mcpr-table .mp-selected td:first-child { border-inline-start:3px solid var(--blue-500,#3589df); }
.mcpr-table .mp-actions { display:flex; align-items:center; gap:6px; }
.mcpr-table .mp-actions .btn { white-space:nowrap; padding:5px 9px; font-size:12px; }
.mcpr-table .mp-name small { white-space:nowrap; }
.mcpr-table .mp-name strong { overflow-wrap:anywhere; }
.mcpr-balances tr[hidden] { display:none!important; }
@media (max-width: 900px) {
	.mcpr-table :is(td,th) { padding:9px 7px; }
	.mcpr-balances .mp-overview { gap:8px 14px; }
	.mcpr-balances .mp-overview strong { font-size:16px; }
	.mp-overview > div:last-child:nth-child(3) { text-align:start; margin-inline-start:0; }
	.mcpr-balances .mp-tools { gap:6px; }
	.mp-tools .mp-search { width: min(190px,100%); }
	.mcpr-balances .mp-scroll { max-height: clamp(130px, calc(100dvh - 440px), 52vh); }
}

.mcpr-summary :is(td,th) { padding-inline:7px; }
.mcpr-summary .btn.mp-balance { margin:0; min-height:0; height:auto; padding:0; }
.mcpr-summary .mp-links { font-size:12px; direction:ltr; }
.mcpr-summary .mp-links small { font-size:inherit; }
.mcpr-summary .mp-company strong { font-weight:600; }
.mcpr-summary .mp-company span { font-size:11px; margin-inline-start:6px; color:var(--text-muted); }
.mcpr-summary .mp-num .mp-balance { font-weight:600; text-decoration:underline; text-underline-offset:3px; }
.mcpr-summary .mp-badge { border-radius:var(--border-radius-full,99px); }
.mcpr-summary .mp-company small { max-width:270px; }
`;
	document.head.appendChild(style);
}

async function render_company_summary(frm) {
	ensure_payroll_styles();
	const submitted = frm.doc.docstatus === 1;
	frm.toggle_display("company_summary_html", submitted);
	frm.toggle_display("companies", !submitted);
	if (!submitted || !frm.fields_dict.company_summary_html) return;
	const escape = (value) => frappe.utils.escape_html(String(value || ""));
	const steps = await company_processing_steps(frm);
	const summaries = new Map();
	(frm.doc.companies || []).forEach((row) => {
		if (!summaries.has(row.company)) summaries.set(row.company, {company: row.company, account: row.payroll_payable_account, currency: row.currency, gross: 0, employees: new Set()});
		const item = summaries.get(row.company); item.gross += flt(row.gross_salary);
	});
	(frm.doc.employees || []).forEach((row) => {
		if (!summaries.has(row.company)) summaries.set(row.company, {company: row.company, account: "", currency: "", gross: 0, employees: new Set()});
		if (row.status !== "Remove") summaries.get(row.company).employees.add(row.employee);
	});
	const rows = steps.map((step, index) => {
		const item = summaries.get(step.company);
		function entryLink(key, doctype) {
			const items = step[key];
			if (!items.length) return "";
			const name = items[0].name;
			if (items.length === 1) return frappe.utils.get_form_link(doctype, name, true, escape(name));
			return `<button type="button" class="btn btn-link mp-balance" data-group="${index}" data-kind="${key}">${escape(name)} (+${items.length-1}) ▾</button>`;
		}
		const status = payroll_step_status(step);
		const verified = step.settlement && !step.settlement.missing;
		const gross = verified ? step.settlement.gross : item?.gross;
		const net = verified ? format_currency(step.settlement.net, item?.currency, 2) : "—";
		const balance = step.settlement?.outstanding;
		const amount = balance == null || (step.settlement.missing && !balance)
			? "—" : format_currency(balance, item?.currency, 2);
		const unpaid = balance > 0
			? `<button class="btn btn-link mp-balance" type="button" data-unpaid="${index}" title="${escape(__("Remaining Unpaid Amount"))}">${amount}</button>` : amount;
		const [label, ...details] = status.label.split(" · ");
		return `<tr>
			<td class="mp-company"><strong>${escape(step.company)}</strong><span>${escape(item?.currency)}</span><small class="d-block">${escape(item?.account)}</small></td>
			<td class="mp-num">${item?.employees.size || 0}</td>
			<td class="mp-num">${format_currency(gross || 0, item?.currency, 2)}</td>
			<td class="mp-num mp-emphasis">${net}</td><td class="mp-num">${unpaid}</td>
			<td class="mp-links">${entryLink("payroll","Payroll Entry")}<small class="d-block">${entryLink("banks","Journal Entry")}</small></td>
			<td><span class="mp-badge mp-${status.color}">${escape(label)}</span>
				${details.length ? `<small>${escape(details.join(" · "))}</small>` : ""}</td></tr>`;
	}).join("");
	frm.fields_dict.company_summary_html.$wrapper.html(`<div class="mp-scroll table-responsive"><table class="mcpr-table mcpr-summary">
		<thead><tr><th scope="col">${__("Company")}</th>
		${["Employees","Gross Salary","Net Salary","Unpaid"].map(label => `<th scope="col" class="mp-num">${__(label)}</th>`).join("")}
		<th scope="col">${__("Linked Entry")}</th><th scope="col">${__("Status")}</th></tr></thead>
		<tbody>${rows}</tbody></table></div>`);
	frm.fields_dict.company_summary_html.$wrapper.off("click.entries").on("click.entries", "[data-group]", event => {
		const {group, kind} = event.currentTarget.dataset;
		const step = steps[group];
		const type = kind === "banks" ? "Journal Entry" : "Payroll Entry";
		const chooser = new frappe.ui.Dialog({
			title: __(kind === "banks" ? "Bank Entry" : type) + " · " + escape(step.company),
			fields: [{fieldtype:"HTML", fieldname:"links"}],
		});
		chooser.fields_dict.links.$wrapper.html(step[kind].map(item =>
			`<div class="d-flex flex-wrap justify-content-between border-bottom py-3">
				${frappe.utils.get_form_link(type,item.name,true,escape(item.name))}
				<span>${escape(item.date || item.posting_date)} · ${item.docstatus === 0 ? __("Draft") : item.docstatus === 1 ? __("Submitted") : ""}</span>
			</div>`).join("")).on("click","a",()=>chooser.hide());
		chooser.show();
	});
	frm.fields_dict.company_summary_html.$wrapper.off("click.unpaid").on("click.unpaid", "[data-unpaid]", event => {
		const company = steps[Number(event.currentTarget.dataset.unpaid)].company;
		return show_unpaid_employees(frm, company, summaries.get(company)?.currency);
	});
}

async function record_payroll_payment(frm, company, account, list, parts, dialog) {
	if (parts !== undefined && (!Array.isArray(parts) || parts.length !== list.length ||
		list.some((_,i) => !Array.isArray(parts[i]) || !parts[i].length))) {
		frappe.throw(__("Check the selected salary accounts and amounts."));
	}
	const journals = await frappe.xcall("accounting_custom.accounting.payroll_settlement.pay_selected", {
		payroll_run: frm.doc.name, company, account,
		selected: list.map((r,i) => ({
			payroll_employee:r.payroll_employee, payroll_entry:r.payroll_entry, amount:r.payable, state:r.state,
			...(parts ? {parts:parts[i]} : {}),
		})),
	});
	dialog.hide();
	await frm.reload_doc();
	show_payment_payslips(frm, journals);
}

function payslip_layout_control(container, initial) {
	const label = $("<label>", {class:"d-flex align-items-center mb-0 mr-3"}).appendTo(container);
	$("<strong>", {class:"mx-2", text:__("Payslips per A4 page")}).appendTo(label);
	const layout = $("<select>", {class:"form-control w-auto"}).appendTo(label);
	for (const n of [1, 4, 6]) $("<option>", {value:n, text:n}).appendTo(layout);
	const saved = initial || localStorage.getItem("accounting_payslips_per_a4");
	layout.val(["1","4","6"].includes(saved) ? saved : "1");
	layout.on("change", () => localStorage.setItem("accounting_payslips_per_a4", layout.val()));
	return layout;
}

async function select_payslips(frm) {
	const slips = await frappe.xcall("accounting_custom.accounting.payroll_receipt.payment_choices", {
		payroll_run:frm.doc.name,
	});
	if (!slips.length) return frappe.msgprint(__("No submitted salary payments found."));
	const dialog = new frappe.ui.Dialog({
		title:__("Select Payslips to Print"), size:"extra-large",
		fields:[{fieldtype:"HTML",fieldname:"picker"}],
		primary_action_label:__("Preview"),
		primary_action() {
			const ids = checks.filter(":checked").get().map(el => [slips[el.value].employee, slips[el.value].journal]);
			if (ids.length) show_payment_payslips(frm, [], ids, layout.val());
		},
	});
	const esc = frappe.utils.escape_html;
	const root = dialog.fields_dict.picker.$wrapper;
	root.html(`<div class="mcpr-balances"><div class="mp-tools">
		<input type="search" class="form-control mp-search" placeholder="${__("Search employees")}" aria-label="${__("Search employees")}">
		<strong class="mp-count" aria-live="polite"></strong>
		<button type="button" class="btn btn-link mp-clear">${__("Clear selection")}</button></div>
		<div class="mp-scroll"><table class="mcpr-table"><thead><tr>
		<th><input type="checkbox" class="all" aria-label="${__("Select visible rows")}"></th>
		<th>${__("Employee")}</th><th>${__("Bank Entry")}</th><th>${__("Payment")}</th><th class="mp-num">${__("Amount")}</th><th class="mp-num">${__("Remaining")}</th>
		</tr></thead><tbody>${slips.map((s,i) => `<tr><td><input id="pick-slip-${i}" type="checkbox" value="${i}"></td>
		<td><label for="pick-slip-${i}">${esc(frappe.boot.lang === "ar" && s.employee_name_arabic || s.employee_name)}<small>${esc(s.employee)}</small></label></td>
		<td>${esc(s.journal)}<small>${esc(frappe.datetime.str_to_user(s.date))}</small></td>
		<td><span class="mp-badge mp-${Number(s.balance)>0?"orange":"green"}">${Number(s.balance)>0?__("Partial Payment"):__("Final Payment")}</span></td>
		<td class="mp-num">${esc(format_currency(s.amount,s.currency,2))}</td>
		<td class="mp-num">${esc(format_currency(s.balance,s.currency,2))}</td></tr>`).join("")}
		</tbody></table></div></div>`);
	const layout = payslip_layout_control(root.find(".mp-tools"));
	const checks = root.find("tbody :checkbox");
	const visible = () => checks.filter((_,el) => !el.closest("tr").hidden);
	function update() {
		const shown = visible();
		const checked = shown.filter(":checked").length;
		const count = checks.filter(":checked").length;
		root.find(".all").prop("checked",!!checked && checked === shown.length)
			.prop("indeterminate",!!checked && checked < shown.length).prop("disabled",!shown.length);
		root.find(".mp-count").text(__("Selected")+" · "+count+" / "+slips.length +
			(count > checked ? " · "+(count-checked)+" "+__("hidden by search") : ""));
		dialog.get_primary_btn().prop("disabled",!count);
	}
	root.find(".mp-search").on("input", e => {
		const q = e.target.value.trim().toLowerCase();
		checks.each((i,el) => {
			const s = slips[i];
			el.closest("tr").hidden = ![s.employee,s.employee_name,s.employee_name_arabic,s.name,s.journal,s.date].join(" ").toLowerCase().includes(q);
		});
		update();
	});
	checks.on("change",update);
	root.find(".all").on("change",e => {visible().prop("checked",e.target.checked); update();});
	root.find(".mp-clear").on("click",() => {checks.prop("checked",false); update();});
	dialog.show();
	update();
}

function show_payment_payslips(frm, journals, selection = [], initialLayout) {
	const preview = new frappe.ui.Dialog({
		title: selection.length ? __("Print Payslips") : __("Payment Recorded") + " · " + __("Print Payslips"),
		size: "extra-large",
		fields: [{fieldtype:"HTML", fieldname:"receipts"}],
		primary_action_label: __("Print"),
		primary_action() { frame[0].contentWindow.print(); },
	});
	const root = preview.fields_dict.receipts.$wrapper;
	const bar = $("<div>", {class:"d-flex align-items-center flex-wrap mb-2"}).appendTo(root);
	const layout = payslip_layout_control(bar, initialLayout);
	for (const name of journals) {
		$("<a>", {class:"mr-3", href:frappe.utils.get_form_link("Journal Entry", name), text:name, target:"_blank"}).appendTo(bar);
	}
	const warning = $("<div>", {class:"text-danger mb-2"}).hide().appendTo(root);
	const frame = $("<iframe>", {title:__("Print Payslips"), style:"width:100%;height:62vh;border:0"}).appendTo(root);
	function render() {
		preview.get_primary_btn().prop("disabled", true);
		const params = new URLSearchParams({doctype:frm.doctype, name:frm.doc.name,
			format:"Payroll Payslips - " + layout.val() + " per A4", no_letterhead:"1", salary_payments:journals.join(",")});
		if (selection.length) params.set("payslip_cards", JSON.stringify(selection));
		frame.attr("src", "/printview?" + params);
	}
	frame.on("load", () => {
		const cards = Array.from(frame[0].contentDocument?.querySelectorAll(".batch-grid .ps") || []);
		const overflow = cards.some(card => card.classList.contains("ps-installment") && card.scrollHeight > card.clientHeight + 1);
		const incomplete = selection.length > 0 && selection.length !== cards.length;
		warning.text(incomplete ? __("Some selected payslips could not be loaded.") :
			__("Payment history exceeds the available space. Choose fewer payslips per A4.")).toggle(overflow || incomplete);
		preview.get_primary_btn().prop("disabled", !cards.length || overflow || incomplete);
	});
	layout.on("change", render);
	preview.show();
	render();
}

async function open_partial_payment(frm, rows, currency, paymentAccount, submit) {
	const esc = value => frappe.utils.escape_html(String(value ?? ""));
	const money = value => format_currency(value, currency, 2);
	const groups = [];
	// Bound concurrent reads on large selections. Submission revalidates every allocation.
	for (let i = 0; i < rows.length; i += 4) {
		groups.push(...await Promise.all(rows.slice(i,i+4).map(row =>
			frappe.xcall("accounting_custom.accounting.payroll_partial.load_sources", {
				payroll_run:frm.doc.name, payroll_entry:row.payroll_entry, employee:row.payroll_employee,
			}))));
	}
	const missing = groups.findIndex(group => !group.length);
	if (missing !== -1) return frappe.msgprint(esc(rows[missing].employee_name) + " · " + __("No matching salary allocation found."));
	const dialog = new frappe.ui.Dialog({
		title: __("Revise Payroll") + " · " + __("Pay Partially"), size:"extra-large",
		fields:[{fieldtype:"HTML", fieldname:"split"}],
		primary_action_label: __("Record Partial Payment"),
		async primary_action() {
			const parts = update();
			if (!parts || busy) return;
			busy = true;
			dialog.get_primary_btn().prop("disabled", true);
			try {
				await submit(parts);
				dialog.hide();
			} finally {
				busy = false;
				update();
			}
		},
	});
	let busy = false;
	const wrapper = dialog.fields_dict.split.$wrapper;
	wrapper.html(`<div class="text-muted">${esc(paymentAccount)} · ${esc(frappe.datetime.get_today())}</div>
		<p>${__("Select salary accounts and enter the amounts already paid. This submits a Bank Entry without changing salary or deductions.")}</p>
		<div class="mp-splits" style="max-height:52vh;overflow:auto"></div>
		<strong class="mp-total d-block mt-3" aria-live="polite"></strong>`);
	const editors = rows.map((row,i) => makeEditor(row,groups[i]));
	function update() {
		const values = editors.map(read => read());
		const valid = values.every(v => v.parts);
		wrapper.find(".mp-total").text(__("Payment") + " · " + money(values.reduce((sum,v)=>sum+v.total,0)/100));
		dialog.get_primary_btn().prop("disabled",busy || !valid);
		return valid ? values.map(v => v.parts) : null;
	}
	dialog.show();
	update();

	function makeEditor(row,sources) {
		const root = $("<section class='mb-3'>").appendTo(wrapper.find(".mp-splits"));
		const centerTotals = new Map();
		for (const source of sources) {
			centerTotals.set(source.center, (centerTotals.get(source.center) || 0) + Math.round(source.available * 100));
		}
		const shared = sources.some(s => centerTotals.get(s.center) > Math.round(s.center_limit * 100));
		root.html(`<div class="py-2"><strong>${esc(row.employee_name)} · ${esc(row.employee)}</strong> · ${esc(row.payroll_entry)}</div>
			${shared ? `<p class="text-muted">${__("Some components share a remaining cost center balance. Their individual limits cannot be added together.")}</p>` : ""}
			<div style="overflow-x:auto"><table class="table table-bordered">
			<thead class="bg-light" style="position:sticky;top:0"><tr>
			<th><input type="checkbox" class="all" aria-label="${__("Select All")}"></th>
			${["Salary Component","Source Account","Cost Center","Available","Pay This Time"].map(k=>`<th>${esc(__(k))}</th>`).join("")}
			</tr></thead><tbody>${sources.map((s,i)=>`<tr data-index="${i}">
			<td><input type="checkbox" aria-label="${esc(s.component)}"></td><td>${esc(s.component)}</td>
			<td>${esc(s.account)}</td><td>${esc(s.center)}</td><td class="text-right">${esc(money(s.available))}</td>
			<td><input type="number" step="0.01" min="0.01" max="${s.available}" value="${s.available.toFixed(2)}"
				aria-label="${esc(s.component)} · ${esc(s.account)}" class="form-control text-right" style="min-width:115px"></td>
			</tr>`).join("")}</tbody></table></div>
			<div class="summary bg-light rounded p-3 mt-2"></div><div class="error text-danger mt-2" role="alert"></div>`);
		const checks = root.find("tbody :checkbox");
		const cents = value => Math.round(Number(value) * 100);
		function read() {
			const parts = [], centers = new Map();
			let total = 0, error = "";
			checks.filter(":checked").each((_, box) => {
				const tr = $(box).closest("tr");
				const source = sources[Number(tr.attr("data-index"))];
				const input = tr.find("input[type=number]")[0];
				const value = cents(input.value);
				if (!input.validity.valid || !value || value > cents(source.available)) error = __("Check the selected salary accounts and amounts.");
				const used = (centers.get(source.center) || 0) + value;
				centers.set(source.center, used);
				if (used > cents(source.center_limit)) error = __("Selected amounts exceed the unpaid cost center balance.") + " " + source.center + " · " + money(source.center_limit);
				parts.push({component:source.component, account:source.account, center:source.center, amount:input.value});
				total += value;
			});
			root.find(".all").prop("checked", parts.length === checks.length).prop("indeterminate", !!parts.length && parts.length < checks.length);
			if (!error && total >= cents(row.payable)) error = __("Enter less than the payable balance or use Pay Now.");
			root.find(".summary").text([__("Payable Now")+" "+money(row.payable), __("Payment")+" "+money(total/100),
				__("Remaining Unpaid Amount")+" "+money((cents(row.balance)-total)/100)].join("   ·   "));
			root.find(".error").text(error);
			return {total, parts: !error && parts.length ? parts : null};
		}
		root.on("change",".all", e => {checks.prop("checked",e.target.checked); update();});
		checks.on("change",update);
		root.on("input","input[type=number]", e => {$(e.target).closest("tr").find(":checkbox").prop("checked",true); update();});
		return read;
	}
}

async function show_unpaid_employees(frm, company, currency) {
	const esc = value => frappe.utils.escape_html(String(value ?? ""));
	const money = value => esc(format_currency(value, currency, 2));
	const status = await frappe.xcall("accounting_custom.accounting.payroll_payment_status.company_status",
		{payroll_run: frm.doc.name});
	const rows = status[company]?.details || [];
	if (!rows.length) {
		await render_company_summary(frm);
		return frappe.msgprint(__("No outstanding salaries found."));
	}
	const canRevise = frm.doc.status === "Completed" &&
		["Accounts Manager", "System Manager"].some(role => frappe.user_roles.includes(role));
	const account = status[company].payment_account;
	const canPay = canRevise && account && frappe.model.can_submit("Journal Entry");
	const dialog = new frappe.ui.Dialog({
		title: __("Remaining Unpaid Amount") + " · " + esc(company),
		size: "extra-large", fields: [{fieldtype:"HTML", fieldname:"balances"}],
		...(canPay ? {primary_action_label: __("Pay Selected"), primary_action: () => pay(selected())} : {}),
	});
	const wrapper = dialog.fields_dict.balances.$wrapper;
	const link = (type, name) => frappe.utils.get_form_link(type, name, true);
	const panel = wrapper.closest(".modal-dialog").addClass("mcpr-payment-dialog");
	const body = rows.map((row, index) => {
		const actions = [];
		const eligible = canPay && row.payable > 0;
		if (eligible) {
			actions.push(`<button type="button" class="btn btn-sm btn-primary" data-pay="${index}">${__("Pay Now")}</button>`);
			actions.push(`<button type="button" class="btn btn-sm btn-default" data-partial="${index}">${__("Pay Partially")}</button>`);
		}
		if (canRevise && row.state === "Frozen") {
			actions.push(`<button type="button" class="btn btn-sm btn-default" data-release="${index}">${__("Release")}</button>`);
		}
		const state = row.state === "Unpaid" && row.paid > 0 ? "Partially Paid" : row.state;
		const tone = state === "Frozen" ? "blue" : state === "Deferred" ? "gray" : "orange";
		const drafts = row.drafts.map(name => `<small>${__("Bank Entry Draft")} · ${link("Journal Entry", name)}</small>`).join("");
		return `<tr data-index="${index}"><td class="mp-check">${eligible ? `<input type="checkbox" data-person="${index}" aria-label="${esc(row.employee)}">` : ""}</td>
			<td class="mp-name"><strong dir="auto">${esc(row.employee_name)}</strong>
				<small><bdi>${esc(row.employee)}</bdi> · ${link("Payroll Entry", row.payroll_entry)}</small>${drafts}</td>
			${[row.net,row.paid,row.balance,row.payable].map((v,i) => `<td class="mp-num${i===2?" mp-emphasis":""}">${money(v)}</td>`).join("")}
			<td><span class="mp-badge mp-${tone}">${esc(__(state))}</span>${row.draft && !drafts ? `<small>${__("Bank Entry Draft")}</small>` : ""}</td>
			<td><div class="mp-actions">${actions.join("")}</div></td></tr>`;
	}).join("");
	const payable = rows.reduce((sum, row) => sum + row.payable, 0);
	wrapper.html(`<div class="mcpr-balances">
		<div class="mp-overview">
			<div><small>${__("Remaining Unpaid Amount")}</small><strong dir="ltr">${money(status[company].outstanding)}</strong></div>
			<div><small>${__("Payable Now")}</small><strong dir="ltr">${money(payable)}</strong></div>
			${canPay ? `<div><small>${__("Payment Account")} · ${esc(frappe.datetime.get_today())}</small><bdi>${esc(account)}</bdi></div>` : ""}
		</div>
		<div class="mp-tools"><input class="form-control mp-search" type="search" placeholder="${esc(__("Search employees"))}" aria-label="${esc(__("Search employees"))}">
			<span class="mp-count"></span>
			${canPay ? `<button type="button" class="btn btn-link btn-sm mp-clear">${__("Clear selection")}</button>` : ""}
		</div>
		<div class="mp-scroll"><table class="mcpr-table">
		<thead><tr><th class="mp-check">${canPay ? `<input type="checkbox" class="select-all" aria-label="${__("Select visible rows")}" title="${__("Select visible rows")}">` : ""}</th>
		${["Employee","Net Salary","Already Paid","Unpaid","Payable Now","Status","Payment"]
			.map((label,i) => `<th scope="col" class="${i>0 && i<5?"mp-num":""}">${esc(__(label))}</th>`).join("")}</tr></thead>
		<tbody>${body}</tbody></table><div class="mp-empty" hidden>${__("No matching employees")}</div></div>
		${canPay ? `<div class="mp-notice">${__("Pay Now and Pay Selected submit Bank Entries for payments already made. No funds are transferred. Deferred amounts selected here are released now.")}</div>` : ""}
	</div>`);
	const boxes = wrapper.find("[data-person]");
	const selected = () => boxes.filter(":checked").get().map(el => rows[Number(el.dataset.person)]);
	const visible = () => boxes.filter((_,el) => !el.closest("tr").hidden);
	const selection = $('<strong class="mp-selection" aria-live="polite">').prependTo(panel.find(".modal-footer"));
	const partial = $('<button type="button" class="btn btn-default btn-sm">').text(__("Pay Partially"));
	if (canPay) partial.insertAfter(selection).on("click", () => startPartial(selected()));
	const records = wrapper.find("tbody tr");
	let busy = false;
	function update() {
		const count = records.filter((_,tr) => !tr.hidden).length;
		wrapper.find(".mp-count").text(count + " / " + rows.length + " " + __("Employees"));
		wrapper.find(".mp-empty").prop("hidden", !!count);
		if (!canPay) return;
		const list = selected();
		const shown = visible();
		const checked = shown.filter(":checked").length;
		boxes.each((_,el) => el.closest("tr").classList.toggle("mp-selected", el.checked));
		wrapper.find(".select-all").prop("checked", !!checked && checked === shown.length)
			.prop("disabled", busy || !shown.length).prop("indeterminate", checked > 0 && checked < shown.length);
		wrapper.find(".mp-clear").prop("disabled",busy || !list.length);
		selection.text(__("Selected") + " · " + list.length + " · " + money(list.reduce((v,r) => v + r.payable, 0)) +
			(list.length > checked ? " · " + (list.length - checked) + " " + __("hidden by search") + " · " + __("Clear search to pay all selected employees.") : ""));
		partial.toggle(list.length >= 2).prop("disabled",busy || list.length > checked);
		dialog.get_primary_btn().prop("disabled", busy || !list.length || list.length > checked);
	}
	wrapper.find(".mp-search").on("input", function() {
		const q = this.value.trim().toLowerCase();
		records.each((i,tr) => {
			const r = rows[i];
			tr.hidden = ![r.employee_name,r.employee,r.payroll_entry,...r.drafts].join(" ").toLowerCase().includes(q);
		});
		wrapper.find(".mp-scroll").scrollTop(0);
		update();
	});
	wrapper.find(".mp-clear").on("click", () => {boxes.prop("checked", false); update();});
	async function pay(list, parts) {
		if (!list.length || busy) return;
		busy = true;
		update();
		wrapper.find("input,button").prop("disabled", true);
		try {
			await record_payroll_payment(frm, company, account, list, parts, dialog);
		} finally {
			busy = false;
			wrapper.find("input,button").prop("disabled", false);
			update();
		}
	}
	wrapper.on("change", ".select-all", e => { visible().prop("checked", e.target.checked); update(); });
	boxes.on("change", update);
	wrapper.on("click", "a", () => dialog.hide());
	wrapper.on("click", "[data-pay]", e => pay([rows[Number(e.currentTarget.dataset.pay)]]));
	wrapper.on("click", "[data-partial]", e => {
		const row = rows[Number(e.currentTarget.dataset.partial)];
		return startPartial([row]);
	});
	async function startPartial(list) {
		if (busy || !list.length) return;
		busy = true;
		update();
		try {
			await open_partial_payment(frm, list, currency, account, parts => pay(list, parts));
		} finally {
			busy = false;
			update();
		}
	}
	wrapper.on("click", "[data-release]", e => {
		dialog.hide();
		return fetch_frozen_salaries(frm, rows[Number(e.currentTarget.dataset.release)].payroll_employee);
	});
	dialog.show();
	update();
}

async function show_company_payroll_entries(frm) {
	const steps = await company_processing_steps(frm);
	if (!steps.length) { frappe.msgprint(__("No company Payroll Entries were generated for this run.")); return; }
	if (steps.length === 1) { frappe.set_route("Form", "Payroll Entry", steps[0].current.payroll_entry); return; }
	const escape = (value) => frappe.utils.escape_html(String(value || ""));
	const dialog = new frappe.ui.Dialog({title: __("Continue Payroll Processing"), fields: [{fieldtype: "HTML", fieldname: "payroll_entries"}]});
	const rows = steps.map((step) => {
		const status = payroll_step_status(step);
		const button_class = status.color === "green" ? "btn-default" : "btn-primary";
		return `<div class="d-flex align-items-center justify-content-between border-bottom py-3"><div><div class="font-weight-bold">${escape(step.company)}</div><div class="mt-1"><span class="indicator-pill ${status.color} text-wrap h-auto">${escape(status.label)}</span></div><div class="text-muted small mt-1">${escape(step.current.payroll_entry)}${step.current.bank_entry ? ` · ${escape(step.current.bank_entry.name)}` : ""}</div></div><button class="btn btn-sm ${button_class} open-company-payroll" data-doctype="${escape(status.doctype)}" data-name="${escape(status.name)}">${escape(status.action)}</button></div>`;
	}).join("");
	dialog.fields_dict.payroll_entries.$wrapper.html(`<p class="text-muted mb-2">${__("Each company shows its current payroll and payment progress. Continue with the companies that are still pending.")}</p>${rows}`);
	dialog.fields_dict.payroll_entries.$wrapper.on("click", ".open-company-payroll", (event) => {dialog.hide(); frappe.set_route("Form", event.currentTarget.dataset.doctype, event.currentTarget.dataset.name);});
	dialog.show();
}

for (const child of ["Multi Company Payroll Deduction", "Multi Company Payroll Freeze"]) {
frappe.ui.form.on(child, {
	employee(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const companies = get_employee_companies(frm, row.employee);
		const company = companies.length === 1 ? companies[0] : "";

		frappe.model.set_value(cdt, cdn, "company", company).then(() => {
			map_deduction_employee(frm, cdt, cdn);
		});
	},
	company(frm, cdt, cdn) { map_deduction_employee(frm, cdt, cdn); clear_source(frm, cdt, cdn); },
	source_component(frm, cdt, cdn) { clear_source(frm, cdt, cdn); autofill_source(frm, cdt, cdn); },
	source_account(frm, cdt, cdn) { frappe.model.set_value(cdt, cdn, "source_cost_center", ""); autofill_source(frm, cdt, cdn); },
});
}

function get_source_allocations(frm, row) {
	return (frm.doc.allocation_summary || []).filter((allocation) =>
		allocation.employee === row.employee && allocation.company === row.company && allocation.component === row.source_component
	);
}

function clear_source(_frm, cdt, cdn) {
	frappe.model.set_value(cdt, cdn, "source_account", "");
	frappe.model.set_value(cdt, cdn, "source_cost_center", "");
}

function autofill_source(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	const allocations = get_source_allocations(frm, row);
	const accounts = [...new Set(allocations.map(r=>r.account))];
	if (!row.source_account && accounts.length === 1) frappe.model.set_value(cdt, cdn, "source_account", accounts[0]);
	const cost_centers = [...new Set(allocations.filter(r=>!row.source_account || r.account===row.source_account).map(r=>r.cost_center))];
	if (cost_centers.length === 1) frappe.model.set_value(cdt, cdn, "source_cost_center", cost_centers[0]);
}

function get_employee_companies(frm, employee) {
	if (!employee) return [];

	return [...new Set(
		(frm.doc.employees || [])
			.filter((row) => row.employee === employee && row.company)
			.map((row) => row.company)
	)];
}

function map_deduction_employee(frm, cdt, cdn) {
	const row=locals[cdt][cdn];
	const match=(frm.doc.employees||[]).find(e=>e.employee===row.employee && e.company===row.company);
	frappe.model.set_value(cdt,cdn,"payroll_employee",match?.payroll_employee||"");
}

frappe.ui.form.on("Multi Company Payroll Employee", {
	pay_this_run(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const available = Math.max(0, flt(row.net_salary) - flt(row.previously_paid) - flt(row.frozen_amount));
		if (flt(row.pay_this_run) < 0) frappe.model.set_value(cdt, cdn, "pay_this_run", 0);
		if (flt(row.pay_this_run) > available) frappe.model.set_value(cdt, cdn, "pay_this_run", available);
		frappe.model.set_value(cdt, cdn, "deferred_amount", Math.max(available - flt(row.pay_this_run), 0));
	},
});

function print_payslips(frm, format) {
	const perPage = format.match(/(1|4|6) per A4$/);
	if (perPage) localStorage.setItem("accounting_payslips_per_a4", perPage[1]);
	const url = `/printview?doctype=${encodeURIComponent(frm.doctype)}&name=${encodeURIComponent(frm.docname)}&format=${encodeURIComponent(format)}&no_letterhead=1&trigger_print=1`;
	window.open(url, "_blank");
}

function revision_allocations(allocations, sources) {
	const indexed = allocations.map((a, index) => ({...a, index}));
	if (!sources?.length) return indexed;
	return indexed.filter(a => sources.some(([account, center, component]) =>
		a.account === account && a.cost_center === center && a.component === component));
}

async function open_payroll_revision(frm) {
	const esc = value => frappe.utils.escape_html(String(value ?? ""));
	const api = (method, args) => frappe.xcall("accounting_custom.accounting.payroll_revision." + method,
		{payroll_run: frm.doc.name, ...args});
	const defaults = await api("batch_defaults", {});
	const people = (frm.doc.employees || []).filter(r => r.status !== "Remove").map(r => {
		const totals = defaults.totals?.[r.salary_slip];
		return totals ? {...r, gross_salary:totals[0], deductions:totals[1]} : r;
	});
	const options = ["", "Pay Now", "Freeze", "Freeze Amount", "Defer", "Remove"]
		.map(v => `<option value="${v}">${v ? esc(__(v)) : "—"}</option>`).join("");
	const companies = [...new Set(people.map(r => r.company))];
	const headers = labels => labels.map(v => `<th class="text-nowrap bg-light" scope="col">${esc(__(v))}</th>`).join("");
	const input = (key, label, value = "", type = "text") =>
		`<input class="form-control input-sm" aria-label="${esc(__(label))}" data-key="${key}" type="${type}"
			${type === "number" ? 'min="0" step="0.01" style="width:108px"' : 'style="min-width:150px"'} value="${esc(value)}">`;
	const instruction = `<select aria-label="${esc(__("Payment Instruction"))}" class="form-control" style="min-width:135px" data-key="instruction">${options}</select>`;
	const rows = people.map((r, i) => {
		const allocations = revision_allocations((frm.doc.allocation_summary || []).filter(
			a => a.company === r.company && a.payroll_employee === r.payroll_employee), defaults.sources?.[r.payroll_employee]);
		return `<tr data-index="${i}">
			<td><input type="checkbox" aria-label="${esc(r.employee)}"></td>
			<td class="person"><strong>${esc(r.employee_name)}</strong><br><small>${esc(r.employee)} · ${esc(r.company)}</small></td>
			<td>${instruction}</td>
			<td>${input("gross", "Revised Gross", r.gross_salary, "number")}</td>
			<td>${input("deductions", "Revised Deductions", r.deductions || 0, "number")}</td>
			<td>${input("reason", "Revision Reason")}</td>
			<td>${input("due_date", "Release Date", "", "date")}${input("frozen_amount", "Frozen Amount", "", "number")}</td>
			<td><select class="form-control" style="width:235px" data-key="allocation" aria-label="${esc(__("Allocation"))}">
			${allocations.map(a => `<option value="${a.index}">${esc([a.component,a.cost_center,a.account,a.amount].join(" · "))}</option>`).join("")}</select></td>
		</tr>`;
	}).join("");
	const dialog = new frappe.ui.Dialog({
		title: __("Revise Payroll"), size: "extra-large",
		fields: [{fieldtype:"HTML", fieldname:"sheet"}],
		secondary_action_label: __("Single / Add Employee"),
		secondary_action() { dialog.hide(); open_single_payroll_revision(frm); },
		primary_action_label: __("Preview Financial Differences"),
		async primary_action() {
			const changes = [];
			for (const tr of selected()) {
				const r = people[tr.dataset.index];
				const row = {version:defaults.version, employee:r.employee, company:r.company, posting_date:root.find(".posting").val()};
				for (const el of tr.querySelectorAll("[data-key]:enabled")) row[el.dataset.key] = el.value.trim();
				if (!row.allocation) return frappe.msgprint(__("No matching salary allocation found.") + " " + esc(r.employee));
				if (!row.instruction || !row.reason || !row.gross || !row.deductions || !row.posting_date) {
					return frappe.msgprint(__("Enter the posting date, instruction, gross, deductions and reason for each selected employee.") + " " + esc(r.employee));
				}
				changes.push(row);
			}
			if (!changes.length) return frappe.msgprint(__("Select at least one employee."));
			dialog.disable_primary_action();
			try {
				const plans = await api("preview_batch", {changes});
				const preview = plans.map(p => {
					const amount = v => esc(format_currency(v, p.currency, 2));
					return `<tr><td>${esc(p.employee_name)} · ${esc(p.employee)}<br>${esc(p.company)}</td>
						<td>${esc(__(p.instruction))} ${esc(p.due_date)}<br>${esc(p.reason)}</td>
						<td>${amount(p.previous_gross)} → ${amount(p.revised_gross)}</td>
						<td>${amount(p.previous_deductions)} → ${amount(p.revised_deductions)}</td>
						<td>${amount(p.net_salary)}</td><td>${amount(p.paid)}</td><td>${amount(p.instruction === "Freeze" ? Math.max(0,p.net_salary-p.paid) : p.frozen_amount || 0)}</td>
						<td>${amount(p.release_amount)}<br>${esc(p.payment_account)}</td><td>${amount(p.recovery)}</td>
						<td>${esc(p.component)} · ${esc(p.cost_center)}</td></tr>`;
				}).join("");
				const confirm = new frappe.ui.Dialog({
					title: __("Confirm Payroll Revision") + " (" + plans.length + ")", size:"extra-large",
					fields:[{fieldtype:"HTML", options:`<p>${esc(__("Adjustment Posting Date"))} · ${esc(changes[0].posting_date)}</p>
						<div style="overflow:auto;max-height:55vh"><table class="table table-bordered"><thead style="position:sticky;top:0"><tr>
						${headers(["Employee","Payment Instruction","Gross Salary","Deductions","Net Salary","Already Paid","Frozen Amount","Bank Entry Draft","Recovery","Allocation"])}
						</tr></thead><tbody>${preview}</tbody></table></div>`}],
					primary_action_label: __("Apply Payroll Revision"),
					async primary_action() {
						confirm.disable_primary_action();
						try {
							const results = await api("apply_batch", {changes, tokens:plans.map(p => p.token)});
							confirm.hide();
							dialog.hide();
							frappe.show_alert({message: __("Payroll Revision Applied") + " (" + results.length + ")", indicator:"green"});
							await frm.reload_doc();
						} finally { confirm.enable_primary_action(); }
					},
				});
				confirm.show();
			} finally { dialog.enable_primary_action(); }
		},
	});
	const root = dialog.fields_dict.sheet.$wrapper;
	root.html(`<style>
		.mcpr-edit td { vertical-align:middle; padding:6px; }
		.mcpr-edit .person { position:sticky; inset-inline-start:0; min-width:195px; background:var(--card-bg); }
		.mcpr-edit tr.active-row td { background:var(--control-bg); }
		.mcpr-edit thead { position:sticky; top:0; z-index:2; }
	</style>
	<div class="d-flex flex-wrap align-items-center mb-3" style="gap:10px">
		<input class="form-control search" style="width:200px" placeholder="${esc(__("Search employees"))}">
		<select class="form-control company" style="width:200px"><option value="">${esc(__("All Companies"))}</option>
		${companies.map(c => `<option>${esc(c)}</option>`).join("")}</select>
		<label class="mb-0">${esc(__("Adjustment Posting Date"))} <input class="posting" type="date" value="${frappe.datetime.get_today()}"></label>
		<strong class="count"></strong>
	</div>
	<div class="bulk d-flex flex-wrap align-items-center mb-3" style="gap:8px">
		<div>${instruction}</div><div>${input("reason","Revision Reason")}</div><div>${input("due_date","Release Date","","date")}</div>
		<button type="button" class="btn btn-default fill">${esc(__("Apply to selected rows"))}</button>
	</div>
	<div style="max-height:52vh;overflow:auto"><table class="mcpr-edit table table-bordered mb-0">
	<thead><tr><th class="bg-light"><input type="checkbox" class="all" title="${esc(__("Select visible rows"))}"></th>
	${headers(["Employee","Payment Instruction","Revised Gross","Revised Deductions","Revision Reason","Release Date / Frozen Amount","Allocation"])}</tr></thead>
	<tbody>${rows}</tbody></table></div>`);
	const body = root.find("tbody tr");
	const selected = () => body.filter(":has(:checked[type=checkbox])").get();
	const visible = () => body.filter((_, tr) => !tr.hidden);
	function update() {
		const checked = body.find("input:checked");
		body.removeClass("active-row");
		checked.closest("tr").addClass("active-row");
		const shown = visible();
		const n = shown.find("input:checked").length;
		root.find(".all").prop("checked", !!n && n === shown.length).prop("indeterminate", n > 0 && n < shown.length);
		root.find(".count").text(__("Selected") + " · " + checked.length);
	}
	function toggle(tr) {
		const mode = tr.find('[data-key="instruction"]').val();
		for (const [key, show] of [["due_date",mode==="Defer"],["frozen_amount",mode==="Freeze Amount"]])
			tr.find('[data-key="'+key+'"]').toggle(show).prop("disabled", !show);
	}
	root.find('.bulk [data-key="reason"]').attr("placeholder", __("Revision Reason"));
	body.each((_,tr) => toggle($(tr)));
	root.on("input change", ".search,.company", () => {
		const company = root.find(".company").val(), q = root.find(".search").val().trim().toLowerCase();
		body.each((i,tr) => { const r=people[i]; tr.hidden = !!((company && company!==r.company) || !(r.employee_name+" "+r.employee).toLowerCase().includes(q)); });
		update();
	});
	root.on("change", ".all", e => {visible().find(":checkbox").prop("checked",e.target.checked); update();});
	root.on("change", "tbody :checkbox", update);
	root.on("input change", "tbody [data-key]", e => {
		const tr = $(e.target).closest("tr");
		tr.find(":checkbox").prop("checked",true);
		toggle(tr);
		update();
	});
	root.on("click",".fill", () => {
		if (!selected().length) return frappe.msgprint(__("Select at least one employee."));
		for (const tr of selected()) {
			root.find(".bulk [data-key]").each((_,el) => {
				if (el.value) $(tr).find('[data-key="'+el.dataset.key+'"]').val(el.value);
			});
			toggle($(tr));
		}
	});
	update();
	dialog.show();
}

function open_single_payroll_revision(frm) {
	const escape = value => frappe.utils.escape_html(String(value ?? ""));
	const call = (method, args) => frappe.xcall("accounting_custom.accounting.payroll_revision." + method,
		{payroll_run: frm.doc.name, ...args});
	const companies = frm.doc.companies.map(row => row.company);
	let serial = 0;
	let choose;
	choose = new frappe.ui.Dialog({
		title: __("Revise Payroll"),
		fields: [
			{fieldname: "company", fieldtype: "Select", label: __("Company"), options: companies, reqd: 1,
				onchange: () => { if (!choose) return; choose.set_value("person", ""); refresh_people(); }},
			{fieldname: "add", fieldtype: "Check", label: __("Add missing employee")},
			{fieldname: "person", fieldtype: "Select", label: __("Employee"), depends_on: "eval:!doc.add"},
			{fieldname: "employee", fieldtype: "Link", options: "Employee", label: __("Employee Profile"),
				depends_on: "eval:doc.add", get_query: () => ({filters: {custom_master_employee: ["is", "not set"]}})},
		],
		primary_action_label: __("Continue"),
		async primary_action(values) {
			const employee = values.add ? values.employee : values.person;
			if (!employee) return frappe.msgprint(__("Select an employee."));
			const request = ++serial;
			const data = await call("load_employee", {employee, company: values.company});
			if (request !== serial) return;
			if (!!data.added !== !!values.add) return frappe.msgprint(__("Check whether the employee is already in this payroll."));
			choose.hide();
			edit(data);
		},
	});
	function refresh_people() {
		const rows = frm.doc.employees.filter(r => r.company === choose.get_value("company"));
		choose.set_df_property("person", "options", ["", ...rows.map(r =>
			({value: r.employee, label: r.employee_name + " · " + r.employee}))]);
	}
	choose.show();
	refresh_people();

	function edit(data) {
		const amount = value => escape(format_currency(value, data.currency, 2));
		const labels = revision_allocations(data.allocations, data.sources).map(a =>
			({value: String(a.index), label: [a.component, a.cost_center, a.account, a.amount].join(" · ")}));
		if (!labels.length) return frappe.msgprint(__("No matching salary allocation found."));
		const dialog = new frappe.ui.Dialog({
			title: data.added ? __("Add Employee") : __("Revise Payroll"),
			size: "large",
			fields: [
				{fieldtype: "HTML", options: `<div class="alert alert-info">
					<strong>${escape(data.employee_name)} (${escape(data.employee)}) · ${escape(data.company)}</strong><br>
					${__("Already Paid")} <b>${amount(data.paid)}</b> &nbsp; · &nbsp;
					${__("Protected deductions")} <b>${amount(data.protected)}</b></div>`},
				{fieldname: "gross", fieldtype: "Currency", precision: 2, label: __("Revised Gross"), default: data.previous_gross},
				{fieldname: "deductions", fieldtype: "Currency", precision: 2, label: __("Revised Deductions"), default: data.previous_deductions},
				{fieldname: "allocation", fieldtype: "Select", label: __("Apply salary and deduction differences to"), options: labels, default: labels[0]?.value},
				{fieldname: "posting_date", fieldtype: "Date", label: __("Adjustment Posting Date"), reqd: 1, default: data.drafts?.[0]?.posting_date || frappe.datetime.get_today()},
				{fieldtype: "Column Break"},
				{fieldname: "instruction", fieldtype: "Select", label: __("Payment Instruction"), reqd: 1,
					options: ["", "Pay Now", "Freeze", "Defer", ...(data.added ? [] : ["Freeze Amount", "Remove"])]},
				{fieldname: "frozen_amount", fieldtype: "Currency", precision: 2, label: __("Frozen Amount"),
					description: __("Reserve this amount from the selected allocation and prepare the remaining balance for payment."),
					depends_on: "eval:doc.instruction=='Freeze Amount'"},
				{fieldname: "due_date", fieldtype: "Date", label: __("Release Date"), depends_on: "eval:doc.instruction=='Defer'"},
				{fieldname: "payment_account", fieldtype: "Link", options: "Account", label: __("Payment Account"),
					default: data.payment_account, get_query: () => ({filters: {company: data.company, account_type: ["in", ["Bank","Cash"]], is_group: 0, disabled: 0}})},
				{fieldname: "reason", fieldtype: "Small Text", label: __("Revision Reason"), reqd: 1},
			],
			...(!data.added && frappe.model.can_submit("Journal Entry") && data.previous_gross - data.previous_deductions > data.paid ? {
				secondary_action_label: __("Pay Partially"),
				async secondary_action() {
					if (flt(dialog.get_value("gross")) !== data.previous_gross ||
						flt(dialog.get_value("deductions")) !== data.previous_deductions || dialog.get_value("instruction")) {
						return frappe.msgprint(__("Apply salary changes before recording a partial payment."));
					}
					const status = await frappe.xcall("accounting_custom.accounting.payroll_payment_status.company_status",
						{payroll_run:frm.doc.name});
					const stats = status[data.company];
					const row = stats?.details.find(r => r.payroll_employee === data.payroll_employee && r.payroll_entry === data.payroll_entry);
					if (!row?.payable || !stats.payment_account) return frappe.msgprint(__("Check the available salary and payroll payment account."));
					return open_partial_payment(frm, [row], data.currency, stats.payment_account,
						parts => record_payroll_payment(frm, data.company, stats.payment_account, [row], parts, dialog));
				},
			} : {}),
			primary_action_label: __("Preview Financial Differences"),
			async primary_action(values) {
				const changes = {...values, employee: data.employee, company: data.company};
				const p = await call("preview", {changes});
				const rows = [
					[__("Gross Salary"), p.previous_gross, p.revised_gross],
					[__("Deductions"), p.previous_deductions, p.revised_deductions],
					[__("Net Salary"), p.previous_gross - p.previous_deductions, p.net_salary],
				];
				const confirmation = new frappe.ui.Dialog({
					title: __("Confirm Payroll Revision"),
					fields: [{fieldtype:"HTML", options: `<p><b>${escape(data.employee_name)} (${escape(data.employee)}) · ${escape(data.company)}</b></p>
						<table class="table table-bordered"><thead><tr><th></th><th>${__("Previous")}</th><th>${__("Revised")}</th></tr></thead>
						<tbody>${rows.map(([name, old, next]) => `<tr><td>${name}</td><td>${amount(old)}</td><td>${amount(next)}</td></tr>`).join("")}</tbody></table>
						<p>${escape(p.instruction)} ${escape(p.due_date)} · ${escape(p.payment_account)}</p>
						${p.frozen_amount ? `<p>${__("Frozen Amount")} <b>${amount(p.frozen_amount)}</b> · ${escape(p.component)} · ${escape(p.cost_center)}</p>` : ""}
						<p>${__("Already Paid")} <b>${amount(p.paid)}</b></p>
						<p>${__("Bank Entry Draft")} <b>${amount(p.release_amount)}</b></p>
						<p>${__("Recovery")} <b>${amount(p.recovery)}</b></p>
						<p>${escape(p.reason)}</p>
						<p class="text-muted">${__("Submitted payments stay unchanged. Any empty payroll draft will be removed.")}</p>`}],
					primary_action_label: __("Apply Payroll Revision"),
					async primary_action() {
						confirmation.disable_primary_action();
						try {
							const result = await call("apply_revision", {changes, token: p.token});
							confirmation.hide();
							dialog.hide();
							const links = [["Payroll Run Revision", result.revision], ["Journal Entry", result.adjustment],
								["Journal Entry", result.bank_draft]].filter(pair => pair[1]);
							frappe.msgprint({title: __("Payroll Revision Applied"), indicator: "green",
								message: links.map(([type, name]) => frappe.utils.get_form_link(type, name, true)).join("<br>")});
							await frm.reload_doc();
						} finally {
							confirmation.enable_primary_action();
						}
					},
				});
				confirmation.show();
			},
		});
		dialog.show();
	}
}

async function fetch_frozen_salaries(frm, employee) {
	const api = "accounting_custom.accounting.salary_freeze.";
	const payroll_run = frm.doc.name;
	const rows = (await frappe.xcall(api + "fetch", {payroll_run})).filter(r => !employee || r.payroll_employee === employee);
	if (!rows.length) return frappe.msgprint(__("No frozen salaries remain on this payroll."));
	const escape = value => frappe.utils.escape_html(String(value ?? ""));
	const dialog = new frappe.ui.Dialog({
		title: __("Frozen Salaries"),
		size: "extra-large",
		fields: [{fieldtype: "HTML", fieldname: "summary"}],
		primary_action_label: __("Release Selected"),
		async primary_action() {
			const selected = wrapper.find("input:checked").map((_, el) => rows[Number(el.value)].id).get();
			if (!selected.length) return frappe.msgprint(__("Select frozen salary rows."));
			dialog.disable_primary_action();
			try {
				const drafts = await frappe.xcall(api + "release", {payroll_run, selected});
				dialog.hide();
				await frm.reload_doc();
				frappe.msgprint({
					title: __("Bank Entry Drafts"), indicator: "green",
					message: drafts.map(name => frappe.utils.get_form_link("Journal Entry", name, true)).join("<br>"),
				});
			} finally {
				dialog.enable_primary_action();
			}
		},
	});
	const wrapper = dialog.fields_dict.summary.$wrapper;
	const headings = ["Employee", "Company", "Salary Component", "Account", "Cost Center", "Reason", "Frozen Amount"];
	wrapper.html(`<p class="text-muted">${__("Release prepares a bank draft. Submitted payments stay unchanged.")}</p>
		<div class="table-responsive"><table class="table table-bordered table-hover">
		<thead><tr><th></th>${headings.map(h => `<th>${escape(__(h))}</th>`).join("")}</tr></thead>
		<tbody>${rows.map((r,i) => {
			const currency = frm.doc.companies.find(c => c.company === r.company)?.currency;
			return `<tr><td><input type="checkbox" value="${i}" aria-label="${escape(r.employee)}"></td>
			${[r.employee,r.company,r.component,r.account,r.center,r.reason].map(v => `<td>${escape(v)}</td>`).join("")}
			<td class="text-right text-nowrap"><b>${format_currency(r.amount,currency,2)}</b></td></tr>`;
		}).join("")}</tbody></table></div>`);
	dialog.show();
}

function update_frozen_totals(frm) {
	if (frm.doc.docstatus !== 0) return;
	const holds = frm.doc.salary_freezes || [];
	for (const row of frm.doc.employees || []) {
		const available = flt(row.net_salary) - flt(row.previously_paid);
		const previous = Math.max(0, available - flt(row.frozen_amount));
		const frozen = holds.filter(h => h.employee === row.employee && h.company === row.company)
			.reduce((sum, h) => sum + flt(h.amount), 0);
		if (flt(row.frozen_amount) === frozen) continue;
		row.frozen_amount = flt(frozen, 2);
		const remaining = Math.max(0, flt(available - frozen, 2));
		row.pay_this_run = flt(previous - flt(row.pay_this_run), 2) === 0
			? remaining : Math.min(flt(row.pay_this_run), remaining);
		row.deferred_amount = flt(remaining - row.pay_this_run, 2);
	}
	frm.refresh_field("employees");
}

frappe.ui.form.on("Multi Company Payroll Freeze", {
	employee: update_frozen_totals,
	company: update_frozen_totals,
	amount: update_frozen_totals,
	salary_freezes_remove: update_frozen_totals,
});
