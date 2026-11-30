from frappe.utils import getdate


def format_hijri_date(posting_date):
	if not posting_date:
		return None

	from hijridate import Gregorian

	date = getdate(posting_date)
	try:
		hijri = Gregorian(date.year, date.month, date.day).to_hijri()
	except OverflowError:
		return None
	return f"{hijri.year}/{hijri.month}/{hijri.day}"
