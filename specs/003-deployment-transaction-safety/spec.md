# SPEC-003 Goals writes during deployment replacement

Verify a create request with `Idempotency-Key` when the Goals API receives `SIGTERM` and when the host forces the process to stop. Each case starts the installed `goals-api` command against a temporary PostgreSQL cluster and a loopback authorization service. The authorization service keeps its execution state across API process replacements.

| ID | Acceptance | Test case |
| --- | --- | --- |
| AC-01 | A create already in progress can finish after `SIGTERM` while the host allows it to drain. The client receives HTTP 201. The record, outbox event, and execution refer to the same operation. | `test_create_finishes_after_sigterm` |
| AC-02 | If the process stops with the create transaction open, PostgreSQL rolls back the record and outbox change. A retry with the same key uses the original reserved ID and creates one record and one create event. | `test_retry_after_process_loss_uses_one_record_and_execution[before-commit]` |
| AC-03 | If the process stops after PostgreSQL commits and before the client receives success, a retry with the same key returns the committed record without a duplicate create event. | `test_retry_after_process_loss_uses_one_record_and_execution[after-commit]` |

The test forces termination locally to make each transaction boundary reproducible. A Railway staging rollout should additionally verify health checks, routing to the replacement and the configured host drain duration. The retry guarantee requires callers to keep the same key for the same operation.
