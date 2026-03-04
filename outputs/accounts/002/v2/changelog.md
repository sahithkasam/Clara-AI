Added:

* (none)

Modified:

* after_hours_flow_summary changed from null to "Emergency vs non-emergency handling as defined; emergencies require address."
* business_hours.timezone changed from null to "ET"
* call_transfer_rules changed from "Attempt transfer; if transfer fails, take a message and promise follow-up." to "Transfer timeout is 60 seconds. One retry is allowed."
* emergency_definition[0] changed from "no cooling for senior residents" to "carbon monoxide alarm"
* emergency_definition[1] changed from "carbon monoxide alarm" to "no cooling for senior residents"
* emergency_routing_rules changed from "Transfer emergencies to after-hours line." to "Transfer to after-hours manager. If fails after 60 seconds, take full message and mark urgent."
* integration_constraints changed from "No calendar access; do not schedule appointments." to "No calendar access. Do not schedule appointments."
* office_hours_flow_summary changed from null to "Standard intake and transfer based on request type."

Removed:

* questions_or_unknowns[0] (was "business_hours.timezone")
* questions_or_unknowns[1] (was "after_hours_flow_summary")
* questions_or_unknowns[2] (was "office_hours_flow_summary")
