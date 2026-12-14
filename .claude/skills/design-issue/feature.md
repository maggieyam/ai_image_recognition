# Feature: the high-level design

A feature issue is the **high-level design of one small functionality**. It explains why it's needed, its goal and scope, how it behaves, and how we'll know it works. The detailed designs come afterwards as **three sub-issues** of this issue: UX, end-to-end tests and code. Together, they cover it in enough detail to build without making any more important decisions.

## Keep it to one functionality

It should pass all three checks:
1. **One result:** it gives the user one new ability, or makes one specific technical change. Try writing the goal as a single sentence. If it joins separate results with "and", it's probably more than one feature. Steps towards the same result are fine, as in "press Listen, speak, and see your words as text".
2. **Works on its own:** it's useful and testable without any feature that hasn't been built.
3. **One PR:** it normally fits in one PR that's easy to review.

If it doesn't pass, **stop and suggest how to split it**: list the smaller features in order, and recommend which to design first. For example, "the robot can listen" could include:
- **First feature:** press Listen, speak, and see your words as text.
- **Separate features:** listening all the time, replying, remembering the conversation, and being interrupted while speaking.

Once the user picks one, put the rest under **Out of scope**. If they need a shared structure that nobody has designed yet, suggest a project design first.

Include only the changes this feature needs. If it first needs a large refactor, suggest making that a separate feature.

## If it's part of a project

Follow the parent issue's structure, responsibilities and key decisions. Link to them instead of repeating them. Also check the parent's roadmap: is everything this feature needs already built, and have its experiments been run? If not, tell the user before going further.

If the parent's design turns out to be wrong or is missing something this feature needs, **stop and tell the user**. Explain what you found and suggest a change to the parent. Agree on that change and update the parent before you finish the feature design. If the feature quietly did something different, the project design would no longer be reliable.

## Agree on first

Before the full draft, agree on these with the user in chat:
- The goal, in one sentence.
- What's in scope and what isn't.
- What happens in normal use, and in the edge cases and failures that matter most.
- Draft acceptance criteria.
- Whether it changes the UI, and so needs a UX design.
- Any choice that's hard to change later or that the user will notice.

## The three design sub-issues

**Post the feature issue once the user approves its requirements in chat.** Then the detailed designs follow in this order. Each is a **sub-issue of this issue**, with its own skill and its own approval:

| Order | Sub-issue | Skill | Why it comes here |
|---|---|---|---|
| 1 | UX design | `/design-ux` | It decides what users see and do. The tests check that, and the code supports it |
| 2 | End-to-end tests | `/design-end-to-end-tests` | It decides what must pass for the whole feature, before any code is designed |
| 3 | Code design | `/design-code` | It designs code that makes every test pass |

- **The Designs list tracks them.** Each starts as `Pending:` and becomes a link once its sub-issue is posted.
  - The **UI change** box decides the UX design line. If it's ticked, the line is `Pending: design-ux`. If not, the line is `Not needed: no UI change`. If the issue already holds mockups that are approved with it, the line is `In this issue: <where>`, and no UX sub-issue is needed.
  - Mark the code design **not needed** only if there's nothing to decide about the code, such as changing only wording or CSS.
  - Every feature that changes what users can do needs end-to-end tests.
- **Each design starts only after the ones before it are approved.** It reads their decisions first. After posting, suggest `/design-ux` with the issue number, or `/design-end-to-end-tests` if the UX design isn't needed. Don't start it yourself.
- **Later designs can change the feature issue.** If one changes the agreed behaviour, its skill updates **Behaviour**, **Scope** and the **acceptance criteria** here. Unless the user approves that change in chat, this issue goes back to `pending review`.
- **Each design must agree with the ones before it, including their decisions.** Nothing is implemented until this issue and all three designs are approved.

## Template

```markdown
<What's changing, in 1–2 sentences. Add "Part of #N" or "Needs #N" if it applies.>

## Why
## Goal
## Scope
## Out of scope
## Behaviour
## Alternatives
## Acceptance criteria
- [ ] **AC1:** <a result we can check>
- [ ] **AC2 (manual):** <a result a person must check>
## UI change
- [ ] **Changes the UI, so it needs a UX design.** <tick it and say what users will see or do differently; or leave it unticked and say why the page stays the same>
## Designs
- **UX design:** Pending: design-ux
- **End-to-end tests:** Pending: design-end-to-end-tests
- **Code design:** Pending: design-code
## Open questions
```

Leave out any section that has nothing in it, such as **Alternatives** when there was no real choice or **Open questions** when there are none. Don't write "None". **UI change** and **Designs** are the exceptions. They're always included, and **Designs** always lists all three designs, even when one is marked "Not needed: <reason>".

## What goes in each section

**Why:** the problem today, with evidence from the app, code or earlier issues.

**Goal:** one sentence saying what will be true when this is done.

**Scope / Out of scope:** what this PR will and won't include. Mention nearby work that someone might reasonably expect to be included. If it changes how something already works, say so plainly. Its tests will need to change too, including existing end-to-end tests.

**Behaviour:** what the user or calling code experiences, not how the code does it. Keep it short: a few lines for normal use, and one bullet for each situation below that applies. The UX design will show it in mockups, so don't describe the screens. Cover the situations that apply:
- Nothing given, or input that's invalid or too long.
- Doing something twice, partway through, or while something else is running; cancelling; reloading the page.
- Slow or failed models, requests or devices, and what still works afterwards.
- A missing microphone, speaker, model or permission.

**Alternatives:** for choices that matter at this level, the other real options and why we didn't pick them.

**Acceptance criteria:** together, these must show that the goal has been met. Number them AC1, AC2, … Each one should:
- **Describe a result, not code.** "Stopping cuts off speech mid-word, and the next request is still spoken" works. "Add a `hush()` method" doesn't. For a technical change, the result can be something a developer can check, such as an API response or which parts depend on each other.
- **Cover one thing** that can clearly pass or fail. Include the starting situation if it matters.
- **Use a number and say how it's measured** if it's about speed, memory or quality, including the machine or the set of examples. Don't use words like "fast" on their own.
- **Say `(manual)` if it needs a person**, for example to listen to speech, judge how something looks or try real hardware. Say what they should do and what counts as a pass. Automate any part of the check that can be automated.

Cover normal use, the failures that matter, and any existing behaviour this could break. Each criterion is about what this feature does. Don't list every test, or add what every change must do anyway, such as "the code is clean", "all tests pass" or "the README is still true". Those are checked for every change (`CLAUDE.md`, `code-checker`), so leave them out of **Scope** too.

**UI change:** tick the box if users will see or do anything new or different on the page, such as a control, state, message, wording, layout or an error they'll see. Leave it unticked if only the server, models, speed or code structure change, and the page looks and works the same. Either way, say why on the same line. The user can tick or untick it on GitHub, and later skills read it.

**Designs:** the three sub-issues, as in the template.

**Open questions:** for each, give a recommendation and say whether it blocks the work. The design isn't ready to build until every blocking question is answered. It can still be posted for discussion if the user wants, but say clearly that it isn't ready to build.

## Check before asking for approval

- [ ] The feature passes all three checks for one functionality.
- [ ] Every part of the scope is covered by at least one criterion, and nothing in the issue is outside the scope.
- [ ] Every important behaviour and failure has a criterion.
- [ ] No criterion or scope item is something every change must do anyway, such as passing tests, clean code or a README that's still true.
- [ ] Any change to how something already works is stated in **Scope**.
- [ ] The **UI change** box says why, matches the rest of the issue, and matches the UX design line in **Designs**.
- [ ] **Designs** lists all three sub-issues. Each is pending, or marked as not needed with a reason.
- [ ] It describes what happens, not screens or code. Those belong in the sub-issues.
- [ ] If it has a parent, it follows the parent's design.
- [ ] Once the three designs are posted, someone could build it without making another important decision. Any questions that prevent that are marked as blocking.
