import frappe


RC = "In RC Review"
AM = "In AM Review"
DM = "In DM Review"


def execute():
	name = frappe.db.get_value("Workflow", {"document_type": "Relief Order", "is_active": 1})
	if not name:
		return
	workflow = frappe.get_doc("Workflow", name, for_update=True)
	states = {row.state: row for row in workflow.states}
	if not {RC, DM}.issubset(states):
		return

	def transition(state, action, role, destinations):
		rows = [row for row in workflow.transitions if row.state == state and row.action == action]
		if len(rows) != 1 or rows[0].allowed != role or rows[0].next_state not in destinations:
			frappe.throw(f"Check Relief Order workflow {name}: unexpected {state} / {action} transition.")
		return rows[0]

	forward = transition(RC, "Approve", "Relief Coordinator", (DM, AM))
	back = transition(DM, "Reject", "Department Manager", (RC, AM))
	if AM in states:
		transition(AM, "Approve", "Area Manager", (DM,))
		transition(AM, "Reject", "Area Manager", (RC,))
		if states[AM].allow_edit != "Area Manager" or str(states[AM].doc_status) != "1":
			frappe.throw(f"Check the Area Manager review state in {name}.")
		if forward.next_state == back.next_state == AM:
			return
	else:
		if not frappe.db.exists("Workflow State", AM):
			frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": AM}).insert()
		workflow.append("states", {"state": AM, "doc_status": "1", "allow_edit": "Area Manager"})
		for action, destination, source in (("Approve", DM, forward), ("Reject", RC, back)):
			workflow.append("transitions", {
				"state": AM,
				"action": action,
				"allowed": "Area Manager",
				"next_state": destination,
				"allow_self_approval": source.allow_self_approval,
			})

	forward.next_state = AM
	back.next_state = AM
	workflow.save()
