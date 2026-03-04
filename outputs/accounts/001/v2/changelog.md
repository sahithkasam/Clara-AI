Added:

* (none)

Modified:

* after_hours_flow_summary changed from null to "Greet, ask purpose, confirm emergency; if emergency collect name/phone/address immediately; attempt transfer; if fail take details and reassure follow-up."
* business_hours.timezone changed from null to "ET"
* call_transfer_rules changed from "Try primary on-call number for 30 seconds, then fallback dispatcher number." to "Try primary for 60 seconds, then fallback dispatcher."
* emergency_routing_rules changed from "After hours, transfer to on-call technician. If no answer, call dispatcher." to "1) Transfer to on-call tech 2) If no answer after 60 seconds, transfer to dispatcher"
* integration_constraints changed from "Uses ServiceTrade. Never create sprinkler jobs automatically." to "ServiceTrade is allowed for lookups only. Never create sprinkler jobs."
* office_hours_flow_summary changed from null to "Greet, ask purpose, collect name + phone, route/transfer."

Removed:

* questions_or_unknowns[0] (was "business_hours.timezone")
* questions_or_unknowns[1] (was "after_hours_flow_summary")
* questions_or_unknowns[2] (was "office_hours_flow_summary")
