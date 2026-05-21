# UI Mockup Patterns

Patterns for rendering UI-bearing specs as clickable HTML mockups. Pick the patterns that match what the spec describes; combine freely.

## Marking Elements as Commentable

Every meaningful element in the live view gets `data-commentable` and a descriptive `data-label`. In Comment mode, these become the dev's review anchors — hover any of them and a `+` appears to attach feedback.

```html
<section data-commentable data-label="Step list — 5 steps">
  <header data-commentable data-label="Step list header">Get started</header>
  <ul>
    <li data-commentable data-label="Step 1: Connect repo">…</li>
    <li data-commentable data-label="Step 2: Invite teammate">…</li>
    <!-- ... -->
  </ul>
</section>
```

**Be generous.** Aim for 15-40 commentable elements per page. Labels are what the dev sees in the comments sidebar — make each one stand on its own without surrounding context.

Mark: section headers, components, every interactive control, key data displays, state variants, page chrome. Skip purely decorative or layout-only divs.

Each pattern below assumes you're adding these attributes as you build it.

## Common Surfaces

### Page / Route

A full-page mockup of a single screen. The most common form.

- Wrap in `<main class="min-h-screen ...">` with realistic page chrome (nav, header).
- If the spec describes multiple states for the same page (empty, populated, error), include a toolbar in the Annotated view to switch between them — don't pretend only one state exists.

### Dashboard

A page with multiple data widgets. Each widget is its own component.

- Make every widget hoverable — show a tooltip with the source field from the spec.
- Use **realistic numbers and labels** that match the spec's domain. Random numbers undermine the demo.
- If a widget has filters/date ranges, wire at least one filter to actually change the displayed data (even to a stubbed second state).

### Form / Wizard

A form with validation, multi-step navigation, and submission.

- All inputs should be focusable and accept text.
- Wire client-side validation per the spec — show error states on blur.
- Submit button transitions to a "submitted" state and reveals what the spec says happens next.
- For multi-step wizards: every step is reachable; the progress indicator is wired to the current step.

### Modal / Dialog

A modal triggered from a parent screen.

- Render the parent screen in the background so context is visible.
- Open via a button in the parent, close via X / Esc / backdrop click — all three.
- If the modal has its own internal states (confirmation, form, loading), wire them.

### Table / List

A scrollable data grid.

- 8-15 rows is the sweet spot — enough to look real, few enough to keep the HTML light.
- Headers are sortable if the spec implies sortability; clicking actually reorders rows.
- Row actions (delete, edit, expand) wire to a stub state, not a no-op.
- Empty state is one row click away — the user must be able to see it.

### Settings / Preferences

A configuration surface with grouped controls.

- Group by the spec's grouping, not your own.
- Every toggle and input changes visible state somewhere — even if just a small "would affect X" callout.
- "Save" reveals the saved-state confirmation per the spec.

### Mobile / Compact

A narrow viewport surface.

- Constrain the rendered area to ~390px wide (iPhone) inside a phone-frame div.
- Touch targets ≥ 44px.
- Show realistic mobile chrome (status bar, home indicator) — adds context cheaply.

### Email / Notification

A rendered email, push, or in-app notification.

- Render inside a realistic shell (mail client preview pane, notification toast).
- Show the trigger context — what action in the rest of the product caused this? Even a small button labeled "send sample" is enough.

### CLI / Terminal Output

A spec describing a CLI tool's output.

- Use a `<pre>` block with a terminal-style theme (dark background, monospace).
- Animate the output appearing line-by-line on click of a "run" button — turns a static block into a demonstration of timing.

## State Coverage

For every surface, ask: which states matter? Common ones:

- **Empty** — no data yet (first-time user, filtered to nothing)
- **Loading** — skeleton or spinner
- **Populated** — the happy path
- **Partial** — some data, some gaps
- **Error** — request failed, validation failed, permission denied
- **Locked** — feature gated by plan/role

Don't render all states inline as separate blocks (clutters the Live view). Add a state-switcher in the top toolbar visible only in Annotated view, so the user can step through them.

## Interaction Wiring

- Every button does *something*. Even if it's "show an alert that says 'in spec: would create a new project'".
- Every input accepts focus and typing.
- Every navigation link either navigates within the same HTML (different section/state) or shows a stub destination.
- Hovering anything that's spec-relevant reveals a tooltip with the spec reference.

## Realistic Content Guidance

- **Names of things** — match the spec's domain. A photo-sharing app's mockup has photos, not generic placeholders.
- **People** — use plausible names; avoid "John Doe" / "Jane Smith". One quick way: pull from a small bundled name list inline in the JS.
- **Numbers** — should make sense in context. A "Recent Sales" widget showing 7,439 in the last hour for a small business is suspicious. Pick numbers the spec implies are realistic.
- **Dates** — recent and human ("2 hours ago", "yesterday"), not 1970-01-01.
- **Images** — Unsplash inline URLs work great: `https://images.unsplash.com/photo-...?w=400`. Pick ones that match the domain.
- **Empty states** — write the actual empty-state copy that would ship, not "No data".

## Spec Annotations

In Annotated view, every meaningful element gets a small numbered bubble. Clicking the bubble opens a side panel with:

- The spec section/sentence that mandates this element.
- Any open questions the spec leaves about this element.
- "Decisions made beyond the spec" — note them honestly if you had to invent anything.

Keep annotations focused on load-bearing decisions, not every div. Aim for 6-15 annotations on a typical page mockup.

## Composition

For specs that describe multiple connected surfaces (e.g., a list page + detail page + edit modal), put them all in one HTML with a left-side nav that switches between them. The user should be able to flow through the whole feature in the mockup the same way they would in the shipped product.
