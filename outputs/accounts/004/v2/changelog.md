Added:

* (none)

Modified:

* after_hours_flow_summary changed from null to "Emergency flow requires address."
* business_hours.timezone changed from null to "ET"
* call_transfer_rules changed from "Primary transfer then fallback to monitoring center." to "60 second timeout, then fallback."
* emergency_definition[1] changed from "alarm panel showing fire condition" to "alarm panel fire condition"
* emergency_routing_rules changed from "Route to monitoring center." to "Transfer to monitoring center immediately. If transfer fails after 60 seconds, collect details and notify monitoring center."
* integration_constraints changed from "ServiceTrade is read-only; do not create any jobs." to "ServiceTrade read-only. Never create jobs."
* non_emergency_routing_rules changed from "Collect caller info and system location." to "Collect caller info, site address, and system location."
* office_hours_flow_summary changed from null to "Intake then transfer."

Removed:

* questions_or_unknowns[0] (was "business_hours.timezone")
* questions_or_unknowns[1] (was "after_hours_flow_summary")
* questions_or_unknowns[2] (was "office_hours_flow_summary")
