"""Company gross is earned salary, independent of payment and settlement status."""
from decimal import Decimal


def total_gross(rows):
	return sum((Decimal(str(row.gross_salary or 0)) for row in rows if row.status != "Remove"),
		Decimal("0")).quantize(Decimal("0.01"))
