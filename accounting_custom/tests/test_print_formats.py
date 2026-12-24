from unittest import TestCase
from unittest.mock import patch
import frappe

from accounting_custom.setup.journal_voucher import JOURNAL_VOUCHER_HTML
from accounting_custom.setup.print_formats import (
	_company_conditional_html,
	_add_treasurer_signature,
	_add_other_currency_amounts,
	_dynamic_currency_boxes,
	_accounting_receipt_html,
	_donation_receiver_signature,
	_donation_donor_display_html,
	_islam_forum_html,
	_tullabi_html,
	_muntada_voucher_html,
	_payment_html,
	_receipt_receiver_signature,
	_set_default_voucher_print_formats,
	_standard_company_html,
	_white_voucher_title,
	_individual_payslip_html,
	_batch_payslip_html,
)


class TestMuntadaPrintFormats(TestCase):
	@patch("accounting_custom.setup.print_formats.frappe.clear_cache")
	@patch("accounting_custom.setup.print_formats.frappe.db.set_value")
	@patch("accounting_custom.setup.print_formats.frappe.db.exists", return_value=True)
	def test_each_voucher_doctype_gets_its_correct_default_format(
		self, _exists, set_value, clear_cache,
	):
		_set_default_voucher_print_formats()

		self.assertEqual(
			[(call.args[1], call.args[3]) for call in set_value.call_args_list],
			[
				("Donation Entry", "سند قبض"),
				("Accounting Payment Entry", "سند صرف"),
				("Accounting Receipt Entry", "سند قبض محاسبي"),
				("Multi Donation", "سند قبض - تبرعات متعددة"),
			],
		)
		self.assertEqual(clear_cache.call_count, 4)

	def test_journal_voucher_supports_manual_remarks_and_requested_party_columns(self):
		self.assertIn('doc.user_remark or doc.remark or ""', JOURNAL_VOUCHER_HTML)
		self.assertIn("Financial Remarks:", JOURNAL_VOUCHER_HTML)
		self.assertIn("{{ journal_remarks }}", JOURNAL_VOUCHER_HTML)
		self.assertIn("<th>Party Type</th><th>Party</th>", JOURNAL_VOUCHER_HTML)
		self.assertIn('{{ row.party_type or "" }}', JOURNAL_VOUCHER_HTML)
		self.assertIn('{{ row.party or "" }}', JOURNAL_VOUCHER_HTML)
		self.assertIn("Foreign Currency", JOURNAL_VOUCHER_HTML)
		self.assertNotIn("<th>V. Date</th>", JOURNAL_VOUCHER_HTML)
		self.assertNotIn("<th>Ref.</th>", JOURNAL_VOUCHER_HTML)

	@patch("accounting_custom.setup.journal_voucher.frappe.db.get_value", return_value=None)
	def test_manual_journal_voucher_renders_header_remark_and_party(self, _get_value):
		doc = frappe._dict(
			name="JV-TEST", company="Itihad", posting_date="2026-10-07",
			cheque_no=None, user_remark="Manual journal remarks", remark=None,
			accounts=[frappe._dict(
				account="1000 - Cash", account_currency="USD", debit_in_account_currency=100,
				credit_in_account_currency=0, user_remark=None, party_type="Supplier",
				party="SUP-0001", project=None, cost_center="Main - ITHD", reference_no=None,
			)],
		)

		html = frappe.render_template(JOURNAL_VOUCHER_HTML, {"doc": doc})

		self.assertIn("Manual journal remarks", html)
		self.assertIn("Financial Remarks:", html)
		self.assertIn("Supplier", html)
		self.assertIn("SUP-0001", html)
		self.assertIn("Foreign Currency", html)

	def test_manual_journal_voucher_prints_non_usd_lbp_currency(self):
		doc = frappe._dict(
			name="JV-EUR", company="Itihad", posting_date="2026-10-07",
			cheque_no=None, user_remark="EUR adjustment", remark=None,
			accounts=[frappe._dict(
				account="EUR Cash", account_currency="EUR", debit_in_account_currency=125,
				credit_in_account_currency=0, user_remark=None, party_type=None,
				party=None, project=None, cost_center=None,
			)],
		)
		with patch("accounting_custom.setup.journal_voucher.frappe.db.get_value", return_value=None):
			html = frappe.render_template(JOURNAL_VOUCHER_HTML, {"doc": doc})
		self.assertIn("125.00 EUR", html)

	def test_payment_and_receipt_templates_render(self):
		doc = frappe._dict(
			company="Al Muntada Al Tullabi",
			posting_date="2026-09-19",
			custom_hijri_date="1448/4/8",
			remarks="Test remarks",
			custom_amount_in_words_arabic="مائة دولار فقط لا غير",
			currency_totals=[
				frappe._dict(currency="USD", total_debit=100),
				frappe._dict(currency="LBP", total_debit=1_000_000),
			],
			custom_accounting_rows_copy=[
				frappe._dict(party_name="Test Party", mode_of_payment="CASH USD"),
			],
		)

		payment = frappe.render_template(_muntada_voucher_html(True), {"doc": doc})
		receipt = frappe.render_template(_muntada_voucher_html(False), {"doc": doc})

		self.assertIn("سند صرف", payment)
		self.assertIn("يُصرف إلى:", payment)
		self.assertIn("سند قبض", receipt)
		self.assertIn("وصلنا من:", receipt)
		self.assertIn("Test Party", payment)
		self.assertIn("Test remarks", receipt)
		self.assertIn("100.00", payment)
		self.assertIn("1,000,000", receipt)
		self.assertEqual(payment.count("فقط لا غير"), 1)
		self.assertIn("1448/4/8", payment)
		self.assertIn("2026-09-19", receipt)
		self.assertIn("treasurer_signature.jpg", payment)
		self.assertIn("treasurer_signature.jpg", receipt)
		self.assertIn("A4 portrait", payment)
		self.assertNotIn("﴿", payment)
		self.assertNotIn("background:#000", receipt)

	def test_standard_vouchers_replace_external_treasurer_signature(self):
		html = _add_treasurer_signature(
			'<img src="https://i.imgur.com/t8U9lax.png" alt="treasurer">'
		)

		self.assertIn("/assets/accounting_custom/images/print_formats/treasurer_signature.jpg", html)
		self.assertNotIn("i.imgur.com", html)

	def test_donation_receipt_shows_receiver_name_and_stamp_for_m_tazkarji(self):
		html = _donation_receiver_signature('{{ user.full_name or "" }}')

		self.assertIn('user.full_name or doc.owner or ""', html)
		self.assertIn('"m.tazkarji" in receiver_identifier', html)
		self.assertIn('(receiver_name | lower) == "majida tazkarji"', html)
		self.assertIn("m_tazkarji_receiver_stamp.jpg", html)

		rendered = frappe.render_template(html, {
			"doc": frappe._dict(owner="majida@example.org"),
			"user": frappe._dict(full_name="Majida Tazkarji"),
		})
		self.assertIn("Majida Tazkarji", rendered)
		self.assertIn("m_tazkarji_receiver_stamp.jpg", rendered)

	def test_voucher_titles_have_white_background_and_black_text(self):
		standard = _white_voucher_title(
			".receipt-title { background: #000; color: #fff; font-weight: 700; }"
		)
		muntada = _muntada_voucher_html(payment=True)

		self.assertIn("background:#fff", standard)
		self.assertIn("color:#111", standard)
		self.assertIn("border:1.5px solid #111", standard)
		self.assertIn("background:#fff; color:#111; border:1.5px solid #101957", muntada)

	def test_single_format_selects_design_by_company(self):
		template = _company_conditional_html(
			"STANDARD DESIGN", "MUNTADA DESIGN", "ISLAM FORUM DESIGN"
		)

		muntada = frappe.render_template(
			template, {"doc": frappe._dict(company="Al Muntada Al Tullabi")}
		)
		standard = frappe.render_template(
			template, {"doc": frappe._dict(company="Itihad")}
		)
		islam_forum = frappe.render_template(
			template, {"doc": frappe._dict(company="Al Muntada Islam Forum")}
		)

		self.assertIn("MUNTADA DESIGN", muntada)
		self.assertNotIn("STANDARD DESIGN", muntada)
		self.assertIn("STANDARD DESIGN", standard)
		self.assertIn("ISLAM FORUM DESIGN", islam_forum)
		self.assertNotIn("STANDARD DESIGN", islam_forum)
		self.assertEqual(_standard_company_html(template), "STANDARD DESIGN")

	def test_rebuilding_voucher_skips_nested_else(self):
		variant = "{% if doc.donor %}A{% else %}B{% endif %}"
		standard = "{% for row in rows %}X{% else %}Y{% endfor %}"
		template = _company_conditional_html(standard, variant, variant)
		self.assertEqual(_standard_company_html(template), standard)

	def test_islam_forum_keeps_layout_and_rebrands_organization(self):
		standard = """<div class="organization-name organization-layout-v2">
		<span class="organization-primary">Old Name</span></div>
		<img src="/old-logo.png" style="filter:grayscale(1)">
		<div>STANDARD BODY</div>"""

		html = _islam_forum_html(standard)

		self.assertIn("جمعية الثقافة والتوجيه الاجتماعي", html)
		self.assertIn("علم وخبر ٣٢٥ أ٫د", html)
		self.assertIn("al_muntada_islam_forum_grayscale.png", html)
		self.assertIn("STANDARD BODY", html)

	def test_tullabi_uses_standard_voucher_layout_with_its_branding(self):
		standard = """<div class="receipt-main">STANDARD BODY</div>
		<div class="organization-name organization-layout-v2">
		<span class="organization-primary">Old Name</span></div>
		<img src="/old-logo.png">"""

		html = _tullabi_html(standard)

		self.assertIn('class="receipt-main"', html)
		self.assertIn("STANDARD BODY", html)
		self.assertIn("جمعية المنتدى الطلابي", html)
		self.assertIn("علم وخبر ١٤٢٤/أ د", html)
		self.assertIn("al_muntada_tullabi_logo.png", html)
		self.assertNotIn("muntada-voucher", html)

	def test_payment_format_uses_arabic_branch_name(self):
		html = _payment_html(
			'{{ doc.donor_name or doc.donor or "" }} {{ donor_phone }} {{ user.full_name or "" }}'
		)

		self.assertIn("custom_branch_name_arabic", html)
		self.assertIn("doc.custom_branch", html)
		self.assertIn("payment_row.party_name or payment_row.party", html)
		self.assertNotIn('user.full_name or ""', html)
		self.assertNotIn("m_tazkarji_receiver_stamp.jpg", html)

	def test_repair_preserves_layout_and_upgrades_all_payment_branches(self):
		from accounting_custom.setup.print_formats import (
			LEGACY_PAYMENT_NAMES, PAYMENT_NAMES, PAYMENT_PARTY_DISPLAY, ROW_PARTY_DISPLAY,
			_upgrade_payment_names,
		)

		old = PAYMENT_NAMES.replace(PAYMENT_PARTY_DISPLAY, ROW_PARTY_DISPLAY)
		html = "logo" + old + old + LEGACY_PAYMENT_NAMES + "footer"
		updated = _upgrade_payment_names(html)
		self.assertEqual(updated, "logo" + PAYMENT_NAMES * 3 + "footer")
		self.assertEqual(_upgrade_payment_names(updated), updated)
		with self.assertRaises(ValueError):
			_upgrade_payment_names("unknown layout")

	def test_payment_prefers_arabic_employee_name_and_preserves_fallback(self):
		template = _payment_html('{{ doc.donor_name or doc.donor or "" }}')
		doc = frappe._dict(custom_accounting_rows_copy=[
			frappe._dict(party_type="Employee", party="EMP-1", party_name="English Name"),
			frappe._dict(party_type="Employee", party="EMP-2", party_name="Fallback"),
			frappe._dict(party_type="Supplier", party="SUP-1", party_name="Supplier"),
		])
		from accounting_custom.utils.voucher_print import payment_employee_arabic_name

		records = {
			"EMP-1": frappe._dict(custom_master_employee="MASTER", employee_name="English Name"),
			"MASTER": frappe._dict(custom_first_name_ar="اسم", custom_last_name_ar="الموظف"),
			"EMP-2": frappe._dict(custom_employee_name_ar="  "),
		}
		with patch("frappe.db.get_value", side_effect=lambda dt, key, *a, **kw: records[key]), patch("frappe.get_meta"):
			rendered = frappe.render_template(template, {
				"doc": doc, "payment_employee_arabic_name": payment_employee_arabic_name,
			})
		self.assertEqual(rendered.strip(), "اسم الموظف، Fallback، Supplier")

	def test_payment_replaces_already_transformed_donor_block(self):
		donation_template = _donation_donor_display_html(
			'<span>{{ doc.donor_name or doc.donor or "" }}</span>'
		)
		payment_template = _payment_html(donation_template)
		rendered = frappe.render_template(payment_template, {
			"doc": frappe._dict(custom_accounting_rows_copy=[
				frappe._dict(party_name="اسم المستفيد", party="SUP-0010"),
			]),
		})

		self.assertIn("ACCOUNTING-PAYMENT-PARTY-START", payment_template)
		self.assertIn("payment_row.party_name or payment_row.party", payment_template)
		self.assertNotIn("DONATION-DONOR-DISPLAY-START", payment_template)
		self.assertIn("اسم المستفيد", rendered)

	def test_muntada_payment_receiver_is_always_blank(self):
		payment = _muntada_voucher_html(payment=True)
		receipt = _muntada_voucher_html(payment=False)

		self.assertIn('المستلم:<div class="sign-line"></div>', payment)
		self.assertNotIn("m_tazkarji_receiver_stamp.jpg", payment)
		self.assertNotIn('get_value("User", doc.owner, "full_name")', payment)
		self.assertIn("m_tazkarji_receiver_stamp.jpg", receipt)

	def test_muntada_donation_shows_receiver_stamp_for_m_tazkarji(self):
		donation = _muntada_voucher_html(payment=False, donation=True)
		accounting_receipt = _muntada_voucher_html(payment=False)

		self.assertIn('"m.tazkarji" in receiver_identifier', donation)
		self.assertIn("m_tazkarji_receiver_stamp.jpg", donation)
		self.assertIn("m_tazkarji_receiver_stamp.jpg", accounting_receipt)

	def test_accounting_receipt_uses_party_fallback_and_majida_signature(self):
		template = _accounting_receipt_html('{{ doc.donor_name or doc.donor or "" }} {{ user.full_name or "" }}')
		template = _receipt_receiver_signature(template)
		self.assertIn("receipt_row.party_name or receipt_row.party", template)
		self.assertIn("m_tazkarji_receiver_stamp.jpg", template)

	def test_accounting_receipt_replaces_already_transformed_donor_block(self):
		donation_template = _donation_donor_display_html(
			'<span>{{ doc.donor_name or doc.donor or "" }}</span>'
		)
		receipt_template = _accounting_receipt_html(donation_template)
		rendered = frappe.render_template(receipt_template, {
			"doc": frappe._dict(custom_accounting_rows_copy=[
				frappe._dict(party_name=None, party="SUP-0009"),
			]),
		})

		self.assertIn("ACCOUNTING-RECEIPT-PARTY-START", receipt_template)
		self.assertIn("receipt_row.party_name or receipt_row.party", receipt_template)
		self.assertNotIn("DONATION-DONOR-DISPLAY-START", receipt_template)
		self.assertIn("SUP-0009", rendered)

	def test_standard_receipt_prints_other_currency_totals(self):
		template = _add_other_currency_amounts(
			"<!-- DONOR NAME + PHONE -->", "currency_totals", "total_debit",
		)
		doc = frappe._dict(currency_totals=[frappe._dict(currency="EUR", total_debit=250)])
		html = frappe.render_template(template, {"doc": doc})
		self.assertIn("EUR 250.00", html)

	def test_standard_receipt_uses_actual_two_currencies_in_amount_boxes(self):
		template = _dynamic_currency_boxes(
			'''<!-- =====================================
                         CURRENCY BOXES
                    ====================================== -->
<table><tr><td>{{ usd_amount }}</td><td>{{ lbp_amount }}</td></tr></table>''',
			"currency_totals", "total_debit",
		)
		doc = frappe._dict(currency_totals=[
			frappe._dict(currency="USD", total_debit=35),
			frappe._dict(currency="QAR", total_debit=240),
		])
		html = frappe.render_template(template, {"doc": doc})

		self.assertIn("USD 35.00", html)
		self.assertIn("QAR 240.00", html)
		self.assertNotIn("ل.ل.", html)

	def test_single_currency_keeps_second_amount_box_empty(self):
		template = _dynamic_currency_boxes(
			'''<!-- =====================================
                         CURRENCY BOXES
                    ====================================== -->
<table><tr><td>legacy</td></tr></table>''',
			"currency_totals", "total_debit",
		)
		doc = frappe._dict(currency_totals=[
			frappe._dict(currency="QAR", total_debit=240),
		])
		html = frappe.render_template(template, {"doc": doc})

		self.assertIn("QAR 240.00", html)
		self.assertEqual(html.count('<td class="dynamic-currency-box'), 2)
		self.assertIn("empty-currency-box", html)

	def test_muntada_payment_uses_party_when_party_name_is_empty(self):
		doc = frappe._dict(
			company="Al Muntada Al Tullabi", owner="another.user",
			posting_date="2026-10-07", custom_hijri_date="1448/4/25", remarks="Payment",
			custom_amount_in_words_arabic="مائة دولار فقط لا غير",
			currency_totals=[frappe._dict(currency="USD", total_debit=100)],
			custom_accounting_rows_copy=[frappe._dict(
				party_name=None, party="SUP-0001", mode_of_payment="CASH USD",
			)],
		)

		html = frappe.render_template(_muntada_voucher_html(payment=True), {"doc": doc})

		self.assertIn("SUP-0001", html)
		self.assertNotIn("another.user", html)

	def test_donation_muntada_template_uses_donation_fields(self):
		doc = frappe._dict(
			company="Al Muntada Al Tullabi",
			posting_date="2026-09-19",
			donor="DON-0001",
			donor_name="Test Donor",
			remarks="Donation remarks",
			custom_amount_in_words_arabic="مائة دولار فقط لا غير",
			payments=[
				frappe._dict(currency="USD", donation_amount=100, mode_of_payment="CASH USD"),
			],
		)

		html = frappe.render_template(
			_muntada_voucher_html(payment=False, donation=True), {"doc": doc}
		)

		self.assertIn("Test Donor", html)
		self.assertIn("100.00", html)

	def test_donation_receipt_supports_anonymous_labels_and_professional_title(self):
		template = _donation_donor_display_html(
			'<span>{{ doc.donor_name or doc.donor or "" }}</span>'
		)
		male = frappe.render_template(template, {
			"doc": frappe._dict(is_anonymous_male=1, is_anonymous_female=0),
		})
		female = frappe.render_template(template, {
			"doc": frappe._dict(is_anonymous_male=0, is_anonymous_female=1),
		})

		self.assertIn("فاعل خير", male)
		self.assertIn("فاعلة خير", female)
		self.assertNotIn("فاعلة خير", male)
		self.assertIn("professional_title", template)


	def test_professional_payslip_has_requested_fields_without_removed_ids(self):
		doc = frappe._dict(
			name="CPS-TEST", employee_name="Test Employee",
			employee_name_arabic="محمد أحمد علي", designation="Accountant",
			start_date="2027-03-01", end_date="2027-03-31", currency="USD",
			basic_salary=500, transportation=100, family_allowance=50,
			other_earnings=0, gross_pay=650, tax_deduction=10,
			advance_deduction=40, other_deduction=0, total_deduction=50, net_pay=600,
			deduction_reasons="تأخير: 10 USD\nسلفة راتب: 40 USD",
		)
		html = frappe.render_template(_individual_payslip_html(), {"doc": doc})
		self.assertIn("وثيقة استلام راتب", html)
		self.assertIn("محمد أحمد علي", html)
		self.assertNotIn("Test Employee", html)
		self.assertIn("أسباب الخصومات", html)
		self.assertIn("تأخير: 10 USD", html)
		self.assertIn("600 USD", html)
		self.assertNotIn("MOF #", html)
		self.assertNotIn("NSSF", html)
		self.assertNotIn("رقم الموظف", html)

	def test_batch_payslip_formats_define_exact_page_break_density(self):
		one = _batch_payslip_html(1)
		four = _batch_payslip_html(4)
		six = _batch_payslip_html(6)
		self.assertIn("grid-template-columns:repeat(1,1fr)", one)
		self.assertIn("grid-template-rows:repeat(1,1fr)", one)
		self.assertIn("grid-template-columns:repeat(2,1fr)", four)
		self.assertIn("grid-template-rows:repeat(2,1fr)", four)
		self.assertIn("grid-template-rows:repeat(3,1fr)", six)
		self.assertIn("height:280mm", four)
		self.assertIn("font-size:24px", four)
		self.assertIn("font-size:15px", four)
		self.assertIn("margin-top:auto", four)
		self.assertIn("page-break-after:always", four)
		self.assertIn("loop.index % 4", four)
		self.assertIn("loop.index % 6", six)
		self.assertIn('groupby("employee")', four)
		self.assertIn("A4 portrait", six)
		rendered = frappe.render_template(four, {"doc": frappe._dict(employees=[], start_date="2027-03-01", end_date="2027-03-31")})
		self.assertIn("batch-grid", rendered)
