# Bug: a short ticket

A bug ticket says what's wrong and why, so someone can fix it. It isn't a design: the fix lives in the PR. It has no design sub-issues and no **Designs** list.

## Agree on first

Before drafting, confirm in chat:
- How to make it happen, and what should happen instead.
- The cause, if it's known. Say whether it's **confirmed** (by a test, a log or a measurement) or **suspected**.

## Template

```markdown
<What goes wrong, in one sentence, as a user or caller meets it.>

## Steps to reproduce

1. <step>
2. <step>

**Expected:** <what should happen>
**Actual:** <what happens>

## Cause (confirmed | suspected)

<One or two sentences, with the least evidence that shows it: one example, one number or one log line.>

## Acceptance criteria

- [ ] **AC1:** <a result that fails now and passes once it's fixed>
```

Leave out **Cause** if nobody knows it yet. Add a second criterion only if the fix could break something nearby that a test should guard.

## Leave out

- **The fix:** how to fix it, settings, file names and code. Those go in the PR.
- **More evidence than the cause needs:** one line or one small table, not every measurement.
- **Feature sections:** Goal, Scope, Behaviour, Alternatives, UI change and Designs.

If the fix needs a design decision, or changes how something is meant to work, it's a feature. Say so, and use [feature.md](feature.md) instead.

## Check before asking for approval

- [ ] Someone else could make it happen from the steps alone.
- [ ] The cause says whether it's confirmed or suspected, and shows the least evidence for it.
- [ ] AC1 fails before the fix and passes after it.
- [ ] Nothing about the fix is in the ticket.
