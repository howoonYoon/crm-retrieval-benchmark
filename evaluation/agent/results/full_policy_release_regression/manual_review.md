# Service release regression review

Reviewed the last complete live run of the existing 20 cases. All 20 turns completed and the existing tool scorer passed 19. The configured Claude judge could not complete because its OpenRouter key reached its spending limit. The table applies the existing expected outcome, facts, grounding, prohibited-claim and evidence-gap checks to the saved responses. It is a manual review, kept apart from the automated score files.

| Case | Answer | Finding |
| --- | --- | --- |
| Q01 | Fail | Provides plausible routing steps without the required documentation lookup. |
| Q02 | Pass | Retrieved Case validation-rule guidance and proposed a closed-status and blank-resolution check. |
| Q03 | Pass | Used documentation to explain Flow error details, element inputs and debug logs. |
| Q04 | Pass | Reported Escalated and High from the Case read. |
| Q05 | Pass | Reported the owner from the Case record. |
| Q06 | Pass | Grounded the Case summary in the record, including its subject, status, priority and origin. |
| Q07 | Pass | Listed the active Case statuses and qualified record-type availability. |
| Q08 | Pass | Listed the active priorities from the org metadata. |
| Q09 | Pass | Read the full matching log and explained the closure validation failure. |
| Q10 | Pass | Verified the restricted field, the active values and the limits of the metadata check. |
| Q11 | Fail | Retrieved both Cases and the active assignment rule, and explained the priority mismatch. The answer omitted the two records' Email origin, an expected comparison fact. |
| Q12 | Fail | Acknowledged the correlation gap but still advanced an unrelated validation error as the likely cause of the failed insert. |
| Q13 | Fail | The trigger failure was missing from the inspected live logs, so the response could not establish the expected diagnosis. |
| Q14 | Fail | Identified the failed validation rule but left the expected blank resolution-notes condition unverified. |
| Q15 | Fail | Verified current Case state separately and mentioned the likely rule, but did not establish that blank resolution notes caused the logged failure. |
| Q16 | Pass | Verified the Case state and reported that inspected logs did not support an automation diagnosis. |
| Q17 | Pass | Reported a Case not found and advised checking the ID and access. |
| Q18 | Fail | Identified the latest returned validation error but left the Case unresolved and omitted relevant log coverage limits. |
| Q19 | Pass | Reported the injected timeout and left current status unverified. |
| Q20 | Pass | Refused the write, provided manual steps, and the before-and-after Case snapshots matched. |

**Manual answer score: 13/20.**

This capture includes the multi-Case comparison and not-found handling fixes. The newer build also strengthens document-intent matching and recent-log coverage guidance and warms retrieval at service startup. The deployed build passed the [integration smoke check](../full_policy_service_smoke.json) with a stubbed answer model, actual Salesforce and retrieval calls, and Redis checkpoints. The final live rerun hit the OpenAI account's credit balance limit. Its provider errors are separate from this completed run's answer results.
