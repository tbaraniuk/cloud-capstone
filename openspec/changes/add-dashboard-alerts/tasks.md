## 1. Template

- [x] 1.1 Add `iac/monitoring.yaml` with the SNS topic and the parameters for the thresholds and the periods; verify `cfn-lint` passes
- [x] 1.2 Add the node alarms; verify `cfn-lint` passes
- [x] 1.3 Add the p99 latency alarm and the replication lag alarms; verify `cfn-lint` passes
- [x] 1.4 Add the dashboard with the widgets of design.md; verify `cfn-lint` passes
- [x] 1.5 Add the stack to `iac/root.yaml`; verify `cfn-lint` passes

## 2. Verify

- [ ] 2.1 Deploy and open the dashboard; verify every widget has data after a few requests
- [ ] 2.2 Stop a node for three minutes; verify its alarm goes to `ALARM` and a message reaches the topic
- [ ] 2.3 Start it again; verify the alarm returns to `OK`
