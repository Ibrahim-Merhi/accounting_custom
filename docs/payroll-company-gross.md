# Company gross salary audit and correction

Company gross is the sum of employee gross earnings for that company in this run, excluding removed employees. Pay This Run can be smaller because of deductions, prior payments, deferrals or holds. A linked submitted slip supplies its original gross and net independently when releasing a balance. The release does not charge the original deductions again. Journal turnover is not a salary control total.

## Read-only audit

After the code is available on the target bench, run the following from the bench directory as a System Manager. The audit is independent of migration and reads existing documents only.

```bash
bench --site erp.itihad.org execute accounting_custom.accounting.payroll_gross_audit.audit
```

To inspect just the reported payroll, use

```bash
bench --site erp.itihad.org execute accounting_custom.accounting.payroll_gross_audit.audit --kwargs '{"payroll_run":"MCPR-2026-00009"}'
```

Keep the output with the change request. Inspect each nonzero difference (employee gross minus stored company gross). Compare child IDs, company, employee count, gross, linked submitted slips, allocations and net. Review flags identify records that cannot be corrected automatically. Split company rows are compared in aggregate and excluded from correction. A missing slip contributes nothing to the slip total and blocks correction. Drafts, cancelled runs, incomplete runs and conflicting totals are excluded.

For Itihad on MCPR-2026-00009, verify a single child u30j26veld, 73 employees, stored 35,300, employee gross 35,420, slip gross 35,420, allocations 35,420 and net 35,300. The proposed increase is 120. The confirmed Journal Entry debit and credit of 35,520 remain unchanged, including 100 of PIA turnover.

## Separate correction after explicit approval only

No migration or scheduler executes this procedure. Obtain approval for the specific row and values, take a site backup and use a quiet window. Use a fresh bench console on the approved site. Keep payroll edits paused until verification. The following example is for the reported Itihad row only. Stop if the production audit does not match.

```python
from accounting_custom.accounting.payroll_gross_audit import audit, correct

name = "MCPR-2026-00009"
child = "u30j26veld"
before = next(r for r in audit(name) if r["company"] == "Itihad")
print(before)
```

Only after checking the output and approval, the operator may run this separate block. The helper locks the run, child rows and linked slips, checks the totals again and updates only the specified child gross field. It does not save the parent or run payroll hooks. Capture the before and after output in the approval record.

```python
try:
    if not before["eligible"] or before["net"] != 35300:
        raise ValueError("Stop and review the audit")
    correct(name, "Itihad", child, 35300, 35420, 73, approval=f"APPROVE {name} {child}")
    after = next(r for r in audit(name) if r["company"] == "Itihad")
    if after != dict(before, stored=35420, difference=0, eligible=False):
        raise ValueError("Unexpected change")
    print(after)
    frappe.db.commit()
except Exception:
    frappe.db.rollback()
    raise
```

Re-run the read-only audit from a new session and reload the form. Confirm the gross is 35,420 and net remains 35,300. Do not rebuild payroll, re-post accounting, or cancel or amend linked documents for this correction.
