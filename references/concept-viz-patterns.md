# Concept Visualization Patterns

Patterns for rendering non-UI specs as interactive concept visualizations. Use when the spec describes a backend service, data pipeline, algorithm, library, infrastructure change, or any system without a direct user-facing surface.

The goal is the same as UI mode: make the spec interactive so its edge cases surface. The form is different — instead of a clickable UI, you're building a clickable *concept*.

## Marking Elements as Commentable

Concept visualizations need comment anchors too. Each pipeline stage, each endpoint, each state node, each schema field is a candidate.

```html
<div class="pipeline-stage" data-commentable data-label="Stage 2: Fan out — creates one delivery row per subscription">
  <h3>Fan out</h3>
  <p>Looks up subscriptions, creates one WebhookDelivery per match.</p>
</div>

<div class="endpoint-card" data-commentable data-label="POST /internal/webhooks/publish">
  <!-- ... -->
</div>
```

**Be generous.** A backend spec has fewer visual elements than a UI spec but more *conceptual* elements — every stage, every endpoint, every state, every payload schema, every error mode. 15-40 commentable elements is still the target.

Labels matter even more here: "Stage 4: Worker dequeue" is clear in a sidebar; "stage-4" is not.

## Common Patterns

### API Explorer

For specs describing an HTTP/RPC API.

**Layout:** Left sidebar lists endpoints. Center pane shows the selected endpoint's request/response. Right pane shows live "try it" with editable request body and a fake response that mirrors the spec.

- Every endpoint from the spec gets a row.
- Request schema is rendered as an editable JSON form (field labels, types, descriptions from the spec).
- Hitting "Send" fakes a response — synthesize a realistic one from the spec's response schema.
- Status codes the spec mentions all get a corresponding clickable scenario ("try with invalid auth → 401").
- Annotations link each endpoint back to the spec section that defines it.

### Data Flow Diagram

For specs describing data moving through stages (ETL, pipelines, event streams, queues).

**Layout:** Horizontal flow of boxes connected by arrows. Click a box → opens an inspector showing the data shape entering and leaving that stage.

- Animate flow: clicking "play" sends a token along the arrows with a 1-2s pause at each box.
- Inspector shows: input shape, what this stage does, output shape, error modes, and any caveats from the spec.
- Multiple example payloads — click one to send it through the pipeline and see how each stage transforms it.
- If the spec describes branching/error paths, render them as alternate routes from the failing stage.

### State Machine

For specs describing entities that move through defined states (orders, jobs, accounts, workflows).

**Layout:** Nodes (states) connected by labeled arrows (transitions). Click a transition → opens a panel showing trigger, guards, side effects from the spec.

- Highlight the current state. Click any reachable transition to advance.
- "Reset" button to return to initial state.
- Invalid transitions are visible but disabled, with a tooltip explaining why ("not allowed from state X").
- Side panel shows the full history of the current run — what transitions fired and when.

### Schema Explorer

For specs describing data models, database schemas, or document structures.

**Layout:** A tree or grid of tables/types. Click a field → opens its full description, type, constraints, relationships from the spec.

- Foreign-key relationships are rendered as visual links between tables; clicking the link navigates.
- For each table, show 2-3 realistic example rows that satisfy the spec's constraints — this surfaces ambiguities in the schema fast.
- A "query playground" section where the user can drag fields to compose a join/filter and see the resulting shape.

### Job / Pipeline Visualization

For specs describing scheduled jobs, batch processing, or multi-stage workflows.

**Layout:** Vertical timeline with stages. Each stage is collapsible to show inputs, outputs, retry behavior, timeouts.

- Show timing: a "run" button starts a simulated execution with each stage taking its spec-stated duration (compressed for the demo — 5s per minute of real time).
- Failures: include a toggle on each stage to "make this fail". Watching the failure propagate (retry, dead-letter, alert) validates the spec's error handling.
- A "summary" pane shows the run's outcome: success, failure, partial.

### Sequence Diagram

For specs describing interactions between services or components.

**Layout:** Vertical lanes for each actor. Horizontal arrows for messages, in order. Click an arrow → opens the message payload.

- Step-by-step playback: a "next step" button advances one message at a time.
- For each message: show payload, response, latency budget from the spec, what fails if it times out.
- Branches in the protocol (auth required, retry, fallback) are shown as alternate sequences accessible from a dropdown.

### Algorithm Visualizer

For specs describing an algorithm or computation.

**Layout:** Input on the left (editable), step-by-step execution in the middle, output on the right.

- "Step" button advances one iteration; "Run" runs to completion.
- Highlight the variables that changed at each step.
- Edge cases the spec names (empty input, max size, negative values) each get a preset button.
- For algorithms with complexity claims, render the actual operation count alongside the claimed O() — gaps are signals.

### Config / Policy Explorer

For specs describing configuration schemas, IAM policies, feature flags.

**Layout:** Form on the left (the config), preview on the right (what this config produces or allows).

- Every field has the spec's description as a tooltip.
- The preview is *real* — toggling a permission changes which actions show as allowed/denied.
- "Scenarios" sidebar: preset configs for common cases the spec calls out ("admin user", "guest", "rate-limited tenant").

## Universal Sections

Regardless of pattern, every concept-mode HTML should include:

- **Overview pane** at the top — a one-paragraph synthesis of what this spec does. Pulled from the spec's first section.
- **Glossary** in the side or footer — every term the spec defines, with the spec's definition. Hover anything that uses a term to see its definition inline.
- **Open questions** section — the spec's "TBD"s, "needs decision"s, and ambiguities surfaced as a checklist. This makes incomplete specs visible.

## Annotations

In Annotated view, every interactive element gets a numbered bubble linking back to the spec section it implements. Same convention as UI mode.

For concept visualizations especially, annotations matter — the visualization is itself a *interpretation* of the spec, and annotations make that interpretation auditable.

## Realistic Content Guidance

- **API payloads** — use field values that match the domain (an "Order" has plausible product IDs, not `"foo"`).
- **Data shapes** — populate with 3-5 distinct realistic examples so structural variability is visible.
- **Latencies / sizes** — use the spec's numbers when given; otherwise pick plausible ones and annotate that you did.
- **Error messages** — write the actual user-facing error text the spec implies, not "Error occurred".

## Composition

For specs that span multiple concept patterns (e.g., an API + the state machine of one of its resources + the pipeline that backs it), put them in tabs at the top of the HTML. Each tab is a focused view; the spec view shows the whole markdown.
