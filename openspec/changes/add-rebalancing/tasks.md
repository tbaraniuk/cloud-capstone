## 1. Join and leave

- [x] 1.1 Move the rows to the new shard with writes waiting and reads continuing, switch the ring (disk first, then memory), delete the old copies after the write gate opens; verified by `test_reads_continue_and_writes_wait_while_the_keys_move_to_a_joining_shard` and `test_join_moves_rows_and_registering_again_changes_nothing`
- [x] 1.2 Make `/join-shard` a background task with `GET /join-status/{name}`; verified by `test_failed_join_reports_the_reason_and_the_status_of_an_unknown_shard_is_404`
- [x] 1.3 Add `/leave-shard`; verified by `test_leave_moves_all_rows_to_the_remaining_shard`, `test_leave_of_an_unknown_shard_is_404_and_of_the_last_shard_is_409` and `test_failed_copy_keeps_the_ring_and_writes_resume`
- [x] 1.4 Make the shard poll the status and ask again after `failed` or `idle`; verified by `test_self_registration_and_coordinator_restart`

## 2. Documents

- [x] 2.1 Write [ADR-0018](../../../adrs/0018-rebalancing.md) and update `docs/Output.md` and `docs/defense/M5.md`
- [x] 2.2 Replace the "exclusive lock" wording in ADR-0014 and `add-autoscaling/design.md`, and the "answers when it is done" wording in `docs/defense/M2.md` and `M3.md`; verified by `grep` finding no old wording

## 3. Deployed stack

- [ ] 3.1 Deploy and verify: a new shard joins, the status reaches `done`, reads continue and writes wait while the rows move, and the p99 of writes during the join is written down
