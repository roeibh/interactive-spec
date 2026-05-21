# Feature Flags System Design

## Background

We use a third-party feature flag SaaS today. It costs $40k/year, has high latency to our region, and doesn't model our tenant hierarchy well (we have "tenant" → "workspace" → "user" and the SaaS only knows users). We're replacing it with an in-house system.

## Scope

A small feature-flag system covering: (1) flag evaluation as a library used by our backend services, (2) an admin UI for product managers to configure flags, (3) a syncing pipeline that pushes flag configs from the database to a fast in-memory cache.

Not in scope: A/B test result analysis, ML-driven rollout decisions, percentage rollouts beyond a simple modulo (no consistent hashing across versions in v1).

## Components

### 1. Evaluation Library

Used by every backend service. Synchronous, in-process call.

```ts
flags.isEnabled("new-onboarding-flow", { tenant_id, workspace_id, user_id })
// returns boolean
```

The library reads from a local snapshot updated every 30s from the sync pipeline. Must be sub-millisecond.

### 2. Admin UI

A page in the existing admin app at `/admin/flags`. Lists all flags with: name, description, current rollout state, last edited by/when. Each row clicks through to a detail page.

**Flag detail page** has these sections:
- **Identity** — name (immutable after creation), description (editable).
- **Targeting** — a list of rules evaluated in order. Each rule is: condition (tenant_id in [...], workspace_id in [...], user_id in [...], OR percent-of-traffic), then enabled true/false.
- **Default** — what to return if no rule matches.
- **History** — last 50 changes, who made them, what they changed.

### 3. Sync Pipeline

A small loop that reads from the flags table every 30s, computes the snapshot, and pushes it to a Redis key all services read from on a 30s timer. Atomic swap so services never see a partial snapshot.

## Data Model

```
Flag {
  id: string (flag_...)
  name: string (unique, slug-style: "new-onboarding-flow")
  description: string
  default_value: boolean
  created_at: timestamp
  updated_at: timestamp
  archived: boolean
}

FlagRule {
  id: string
  flag_id: string
  order_index: int
  condition_type: tenant_in | workspace_in | user_in | percent_of_traffic
  condition_value: jsonb  // ["tnt_a", "tnt_b"] or { "modulo": 100, "match_lt": 25 }
  return_value: boolean
  enabled: boolean  // can disable a rule without deleting it
}

FlagHistory {
  id: string
  flag_id: string
  user_id: string  // who made the change
  changed_at: timestamp
  change_summary: jsonb  // before/after diff
}
```

## Behaviors

- **Rule evaluation**: rules are checked in `order_index` order. First matching rule's `return_value` wins. If no rule matches, `default_value` is returned.
- **Editing a flag**: the admin UI optimistically updates the local view, then PATCHes the API, then waits for the sync pipeline confirmation (up to 35s) before showing "synced" status.
- **Archive vs delete**: flags are never deleted, only archived. Archived flags still resolve (to `default_value`) so old code paths don't crash.
- **Audit**: every change writes a `FlagHistory` row.

## Visual (Admin UI)

- Flag list: table with columns name, description, status (a small pill showing "on for 25%", "off", "rule-based"), last edited.
- Detail page: two-column layout. Left is the targeting rules (drag-to-reorder). Right is the live test panel — paste a tenant/workspace/user ID and see what the flag would resolve to.
- History is a collapsed section at the bottom of the detail page.

## Open Questions

- Should the eval library fail open or closed if the local snapshot is stale (>5min)? Lean toward returning `default_value` and emitting a metric.
- Do we want to support multivariate flags (string values, not just boolean)? Not in v1.

## Out of Scope

- Multivariate flags.
- Percentage rollouts with consistent hashing across versions.
- A/B test analysis tooling.
