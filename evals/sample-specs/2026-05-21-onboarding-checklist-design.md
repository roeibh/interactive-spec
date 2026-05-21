# Onboarding Checklist Design

## Background

New users land in our product and immediately hit a blank workspace. Activation drops 38% between sign-up and the first useful action. We need a guided checklist that surfaces the 4-5 things a new user should do in their first session, persists across visits until completed, and rewards completion with a small celebration.

## Surface

A persistent panel anchored to the bottom-right of every authenticated page, collapsed to a small pill by default. Clicking the pill expands it into a checklist card with the steps. Users can dismiss the panel entirely, but it returns after 7 days if any step is still incomplete.

## Steps

The checklist contains exactly these five steps, in this order:

1. **Create your first project** — links to the New Project page. Marked complete when at least one project exists.
2. **Invite a teammate** — opens the invite modal. Marked complete after the first invite is sent (even if not accepted).
3. **Import your data** — links to the Import page. Marked complete after the first import finishes successfully.
4. **Customize your workspace** — links to the Settings page. Marked complete after the user saves any settings change.
5. **Set up notifications** — links to the Notifications page. Marked complete after the user enables any notification.

Each step displays a one-line description and an estimated time ("~2 min"). Time estimates: 2, 1, 5, 3, 2 minutes.

## States

- **Collapsed pill** — circular badge showing remaining count ("3" if 2 of 5 are done). Hover shows a tooltip "3 steps to go".
- **Expanded card** — fixed width 360px, shows the full checklist with completed steps struck through and a checkmark.
- **All complete** — the card transforms into a celebration state with confetti animation, a "You're set!" message, and a "Dismiss" button. After dismiss, the panel never returns.
- **Dismissed** — panel hidden. A small "Show checklist" link appears in the user menu so it's recoverable.

## Visual

- Card uses our primary brand color for the accent (indigo-600).
- Completed steps fade to 50% opacity.
- Active step (the one the user should do next) has a subtle indigo border on the left edge.
- Confetti uses 6 brand colors over 2 seconds, then settles.

## Behaviors

- The checklist polls the backend every 30 seconds while expanded to pick up progress made in other tabs.
- Clicking a completed step is a no-op visually but logs an "explored after complete" analytics event.
- The current step (next incomplete) is highlighted; older incomplete steps below it are dimmed slightly.

## Open Questions

- Should we let admins customize the checklist for their org? Out of scope for v1.
- Time estimates — these are guesses. Should we measure and update them after launch.

## Out of Scope

- Customization per role.
- Multi-language support.
- Mobile-specific layout (assume desktop only for v1).
