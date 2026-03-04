Added:

* (none)

Modified:

* after_hours_flow_summary changed from null to "Emergency collection includes name/phone/address first."
* business_hours.timezone changed from null to "CT"
* call_transfer_rules changed from "Try dispatch for 30 seconds; if fails, collect details and email dispatch." to "Transfer timeout 60 seconds; fallback is message intake."
* emergency_definition[0] changed from "water leak" to "fire alarm"
* emergency_definition[2] changed from "fire alarm" to "water leak"
* emergency_routing_rules changed from "Transfer to 24/7 dispatch." to "Transfer to 24/7 dispatch. If transfer fails after 60 seconds, collect full details and mark emergency for dispatch follow-up."
* integration_constraints changed from "Uses internal ticketing; no external system access." to "Internal ticketing only; do not create tickets automatically."
* office_hours_flow_summary changed from null to "Standard receptionist flow."

Removed:

* questions_or_unknowns[0] (was "business_hours.timezone")
* questions_or_unknowns[1] (was "after_hours_flow_summary")
* questions_or_unknowns[2] (was "office_hours_flow_summary")
