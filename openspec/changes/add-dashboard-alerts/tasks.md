## 1. Template

- [x] 1.1 Add `iac/monitoring.yaml` with the SNS topic and the parameters for the thresholds and the periods; verify `cfn-lint` passes
- [x] 1.2 Add the node alarms; verify `cfn-lint` passes
- [x] 1.3 Add the p99 latency alarm and the replication lag alarms; verify `cfn-lint` passes
- [x] 1.4 Add the dashboard with the widgets of design.md; verify `cfn-lint` passes
- [x] 1.5 Add the stack to `iac/root.yaml`; verify `cfn-lint` passes

## 2. Verify

- [x] 2.1 Deploy and open the dashboard; verify every widget has data after a few requests. Виняток: widget "Failed write quorums and read repairs" порожній, бо збоїв кворуму і read repair ще не було (скріншоти в `docs/Dashboard.md`)
- [x] 2.2 Stop a node for three minutes; verify its alarm goes to `ALARM` and a message reaches the topic. Нода не зупинена, а видалена (сервіс `shard-2-c`); дія SNS виконана успішно (`docs/Dashboard.md`)
- [ ] 2.3 Start it again; verify the alarm returns to `OK`. Пропущено за рішенням користувача: сервіс `shard-2-c` не відновлювали
