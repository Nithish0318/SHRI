# ADR 0002: One-Use Approval Broker & Non-Retry on Unknown Timeout

- **Status:** Accepted
- **Context:** Model-proposed or voice-triggered desktop actions must never replay after denial, target change, or uncertain timeout.
- **Decision:** Bind every `ApprovalTicket` to `request_id`, `target`, and SHA-256 `argument_digest` with a 30s TTL; record outcomes in a deduplication ledger and mark post-write timeouts as `ActionStatus.UNKNOWN`.
- **Consequences:** Duplicate `request_id`s return the recorded outcome without re-executing; `TaskPlan` refuses to auto-retry `UNKNOWN` steps.
