# Payroll revisions

Completion automatically prepares Bank Entry drafts for released amounts. Treasury submission confirms actual payment. No transfer is initiated by payroll.

Use **Actions → Revise Payroll** on a completed, submitted Multi Company Payroll Run. An Accounts Manager or System Manager must also have access to the run and relevant company documents. Each row represents one employee and company. Select multiple rows or edit a cell to select its row. The header checkbox selects visible rows only. Filtering keeps previous selections. Apply a common instruction, release date or reason with **Apply to selected rows**. Preview all selected rows together and confirm once. A failed validation stops the batch.

For an individual payment account override or to add an employee, choose **Single / Add Employee**. Select the employee or check **Add missing employee**. A missing employee must already have a payroll identity, an effective salary profile and an applicable salary structure. The company must be in the run. The preview uses the period profile and scheduled advances. If actual HRMS calculations differ, the transaction stops.

Enter the revised **totals**, including existing deductions. Choose the salary allocation to receive the difference. Changes apply to this payroll period only. A change spanning several expense allocations needs a revision for each allocation. The workflow handles manual payroll deductions against the salary expense. It does not change the advance schedule or statutory deductions. Removal requires reconciled earnings and no deductions.

* **Pay Now** releases the positive difference after all submitted payroll bank payments, including earlier releases. Review and submit the draft only when employees are paid.
* **Freeze** withholds any outstanding salary. Use Pay Now to release it.
* **Defer** withholds payment until the specified date. The daily scheduler creates the draft if this is still the latest instruction. Monitor failed background jobs. It does not transfer funds.
* **Remove** reverses the earnings and excludes the employee from the register for that company. Any excess payment remains recorded for recovery. No automatic future deduction is made.

Preview the figures and apply. The system checks for stale previews, posts the accrual difference on the selected posting date and updates the linked company draft. If a draft becomes empty it is deleted. Multiple drafts, ambiguous bank splits, unsupported currencies and mismatched balances stop the revision.

**Actions → Revision History** includes the reason, actor, previous and revised totals, recovery amount and related vouchers. Use the most recent revision per salary slip for outstanding recovery review. Applying a revision updates the linked managed Salary Slip in place, including component amounts and totals. Revision history retains the previous amounts. The consolidated payslip and register use the revised figures. Submitted accounting vouchers remain available alongside any adjustment journals. Correct errors with a further revision.

## Deployment checks

Back up the site. Run migrations, build assets, clear cache and restart workers. Verify the daily scheduler is enabled. In a staging copy, test a paid employee, a shared draft and an employee on hold. Check each revised payable against the submitted accruals less submitted bank payments. Confirm the totals in the consolidated payslip and payroll register before rolling out to finance.

## Salary freezes

For new salaries, add rows under Salary Freezes before submitting. Pick the employee, company, component, expense account and cost center, then enter a positive amount and a reason. The hold reserves the selected payable without changing earnings, net salary, advances or deductions.

On a submitted run use Revise Payroll and select Freeze Amount. Choose the allocation, leave the salary and deductions unchanged, and check the preview. This prepares the remaining payable for payment. Use Freeze for the full unpaid balance. Release existing component holds before making a separate salary revision for that employee.

Use Actions → Fetch Frozen Salaries on the original completed payroll. Select one or more holds and choose Release Selected. Each selected row releases its full amount into a bank draft. Review and submit only when the employee is actually paid. The release date, user and draft reference are retained. The consolidated payslip shows the reason, hold status and actual submitted payments.

## Recording payroll payments

Open **Remaining Unpaid Amount** in the company summary. Check the displayed company payroll payment account and the amount under **Payable Now**. Use **Pay Now** for one employee or select employees and click **Pay Selected**. These actions immediately submit Bank Entries dated today, one per source Payroll Entry. They record disbursements already made and do not initiate transfers. The payroll run ID serves as the reference when the draft has none.

Selected deferred salaries are released immediately. Frozen amounts stay excluded until released. A shared draft retains the unselected employees. A funding mismatch or stale balance stops the request. Payment requires payroll revision access and Journal Entry permissions.

Both revision forms narrow the allocation choices to the employee’s recorded deduction and component hold sources. Employees without those sources retain their available salary allocations.

## Partial salary payments

Use **Remaining Unpaid Amount → Pay Partially** or **Revise Payroll → Single / Add Employee → Pay Partially**. Select the earning components, expense accounts and cost centers covered by the payment. Editing the prefilled amount also selects the row. For a Basic Salary balance of 400, entering 300 leaves 100 for that component. Use **Pay Now** to settle the entire payable balance.

**Record Partial Payment** submits a Bank Entry for the amounts already paid from the displayed company funding account. It posts against payroll payable and leaves salary earnings, deductions and accruals unchanged. Each selected debit identifies the component and source account in its row remark. An outstanding remainder stays available for a later payment. Frozen amounts still require release.

Older payments without component details reduce the shared cost center balance. Where that history cannot identify which component was paid, the displayed amounts are individual limits subject to the shared balance. The popup and server enforce that balance.
