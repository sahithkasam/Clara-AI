Added:

* (none)

Modified:

* after_hours_flow_summary changed from null to "Confirm emergency and escalate appropriately."
* business_hours.timezone changed from null to "MT"
* call_transfer_rules changed from "Try transfer for 45 seconds then fallback to voicemail intake." to "Try emergency tree for 60 seconds, then fallback to voicemail intake."
* emergency_definition[2] changed from "power outage in critical area" to "outage in critical area"
* emergency_routing_rules changed from "Escalate to emergency phone tree." to "Use emergency phone tree. If transfer fails, collect details and instruct caller to contact emergency services if there is immediate danger."
* integration_constraints changed from "No CRM integration during pilot." to "No CRM integration."
* non_emergency_routing_rules changed from "Collect details; office will call back." to "Collect details; office will call back next business day."
* office_hours_flow_summary changed from null to "Collect name + number; route to electrician dispatch."

Removed:

* questions_or_unknowns[0] (was "business_hours.timezone")
* questions_or_unknowns[1] (was "after_hours_flow_summary")
* questions_or_unknowns[2] (was "office_hours_flow_summary")
