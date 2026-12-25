frappe.ui.form.on("Mode of Payment Assignment", {
	setup(frm) {
		frm.set_query("user", () => ({
			filters: { enabled: 1, name: ["not in", ["Administrator", "Guest"]] },
		}));
		frm.set_query("mode_of_payment", "payment_modes", (doc, cdt, cdn) => {
			const selected = (doc.payment_modes || [])
				.filter(row => row.name !== cdn && row.mode_of_payment)
				.map(row => row.mode_of_payment);
			const filters = { enabled: 1 };
			if (selected.length) filters.name = ["not in", selected];
			return { filters };
		});
	},
});

frappe.ui.form.on("Assigned Payment Mode", {
	mode_of_payment(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		frappe.model.set_value(cdt, cdn, {
			assigned_at: row.mode_of_payment ? frappe.datetime.now_datetime() : null,
			assigned_by: row.mode_of_payment ? frappe.session.user : null,
		});
	},
});
