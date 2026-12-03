## ADDED Requirements

### Requirement: A shard retries registration
A shard SHALL accept requests before it registers, and SHALL repeat the
registration until it succeeds.

#### Scenario: Coordinator not ready
- **WHEN** a shard starts while the coordinator cannot be reached
- **THEN** the shard keeps running and is registered after the coordinator becomes reachable
