> **Draft.** Some tasks depend on the Open Questions of design.md.

## 1. Before code

- [ ] 1.1 Answer the Open Questions of design.md and update the ADRs, specs, and tasks; verify no open question remains
- [ ] 1.2 Record the M2 baseline or the commit it will be measured on; verify it is written down

## 2. Log

- [x] 2.1 Append, `fsync`, and load NDJSON entries; verify tests for restart, unfinished last line, and damaged line
- [x] 2.2 Segments and snapshot; verify restart loads the snapshot and later entries, and offsets continue

## 3. Replication

- [x] 3.1 Follower list from `/fetch` requests, and removal; verify tests of the follower list
- [x] 3.2 `/fetch` with held requests, and writes with W = 2; verify tests: one follower down succeeds, two down fails, concurrent writes get consecutive offsets
- [x] 3.3 Catch-up from the offset of the follower; verify tests: only missed entries are sent, leader restart
- [x] 3.4 Send the snapshot; verify a follower far behind catches up
- [x] 3.5 Leader with an empty disk catches up from the followers; verify tests: confirmed writes are kept, offsets continue, writes fail while a follower is down
- [x] 3.6 `/commit` on the leader; verify tests: answers when the offset is on two replicas, error after the timeout
- [x] 3.7 Marker file of a follower that started empty; verify a follower that restarts before it has caught up answers reads with an error

## 4. Coordinator

- [x] 4.1 Leader report and ring from shard names; verify tests for a new shard, a changed list, and a restart
- [x] 4.2 Writes and migration through the leader; verify migration tests pass with replica sets
- [x] 4.3 Quorum reads with balancing and read repair through `/commit`; verify tests of `quorum-reads`, including leader down with different records

## 5. Deploy

- [ ] 5.1 Check the Fargate task limit and update the budget; verify the result is in `docs/`
- [ ] 5.2 Six replica services (one task each), replica security group rules; verify `cfn-lint` and a deploy
- [ ] 5.3 Stop a follower and then a leader on AWS; verify the behaviour of the specs and no confirmed record is lost
- [ ] 5.4 Update `README.md`; verify by following it
