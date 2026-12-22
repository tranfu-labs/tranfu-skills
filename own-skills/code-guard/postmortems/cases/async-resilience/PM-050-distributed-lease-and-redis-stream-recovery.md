---
id: PM-050-distributed-lease-and-redis-stream-recovery
domain: async-resilience
severity: P0
scope: stack
stack_tags:
  - node-backend
status: active
cluster: distributed-state
one_liner: "Checking distributed write-leases only at task entry allows expired-lease commits during long deletes (use clock_timestamp() before commit); failing a Redis recovery stream aborts already-claimed live messages into timeout redelivery; and second-precision external receipts look older than local millisecond rows."
file_globs:
  - "**/*redis*"
  - "**/*stream*"
  - "**/*lease*"
  - "**/*worker*"
  - "**/*consumer*"
diff_patterns:
  - "XREADGROUP|NOGROUP|clock_timestamp|FOR UPDATE|EPIPE|events\\.once"
keywords:
  - "Redis Streams"
  - "NOGROUP"
  - "consumer group"
  - "distributed lease"
  - "clock_timestamp"
  - "row lock"
  - "EPIPE"
  - "reconnect"
  - "second vs millisecond"
  - "租约"
  - "消费组"
l1_check: "Transaction trigger test expiring lease mid-delete, Redis NOGROUP/WRONGTYPE dual-stream test, and same-second vs real out-of-order timestamp test"
created_at: "2026-12-22"
---

# PM-050 · Mid-Transaction Lease Expiry, Redis Stream NOGROUP Drop & Timestamp Precision Skew

- **Severity**: P0 | **Domain**: `async-resilience` | **Scope**: `stack` (`node-backend`, `postgres`, `redis`)
- **Trigger**: A cleanup job holds a write-lease row lock at start, lease expires mid-delete, and the stale worker still commits; Redis restart drops a recovery stream's consumer group (`NOGROUP`), aborting the loop after live messages were already claimed; reconnect test flakes on old-socket `EPIPE` before `ready`; or whole-second external receipts fail ordering checks against local millisecond timestamps.
- **Root Cause**:
  1. Row locks block concurrent writers but cannot stop wall-clock time; checking lease expiry once at entry misses expiry before `COMMIT`.
  2. Uncaught `NOGROUP` on the second (recovery) stream read aborts processing of the first (live) stream batch, stranding claimed entries in PEL until claim-timeout.
  3. `events.once(client, 'ready')` rejects immediately when an old socket emits `EPIPE` during active disconnect.
  4. Comparing truncated whole-second external timestamps directly against local millisecond timestamps flags in-order same-second events as out-of-order.
- **Fix Pattern**:
  1. Lock the lease row in-transaction and check holder, epoch, and `clock_timestamp() < expires_at` BOTH at start and right before `COMMIT`, rolling back on expiry.
  2. Handle live and recovery stream reads independently; always process claimed live batches; recreate consumer group ONLY on `NOGROUP` (max 1 retry per tick, never on `WRONGTYPE`).
  3. In reconnect tests only, permit `EPIPE` strictly between intentional disconnect and old `close`, then require `close` -> `ready` with incremented connection ID and clean up listeners.
  4. Apply same-second tolerance strictly to verified whole-second external receipts without relaxing auth expiry or real cross-second out-of-order checks.
- **Automated Gate**: DB test with trigger expiring lease mid-delete; Redis test injecting `NOGROUP` and `WRONGTYPE`; timestamp suite testing same-second, cross-second, millisecond out-of-order, and expired receipts.
