# Project: high-level design

A project design explains how the whole system works together, why that structure will be easy to extend, and how much work it will take. Each feature gets its own detailed design later, when the user is ready to build it.

**Getting the level of detail right:** would this sentence still be true if someone rewrote the code inside one part? If so, it belongs here. If not, it belongs in a feature design.

| Belongs here | Belongs in a feature design |
|---|---|
| "Hearing turns sound into text, with the time it was said" | `Ear.listen() -> Utterance` |
| "The user can interrupt the robot while it's speaking" | A **Stop** button and where it goes |
| "Only one part decides whose turn it is to talk" | Which thread it runs on and which lock it holds |

Name existing files and classes only to explain how things work today. Don't name new classes, methods, endpoints or buttons.

## Agree on first

Before the full draft, agree on these with the user in chat:
- The goal, one example of someone using it from start to finish, and what's out of scope.
- The overall structure you recommend, compared with one or two real alternatives. If there's only one sensible option, say why instead of making up others.
- The biggest unknown, and whether to run an experiment before committing to the design.

## Template

```markdown
<What we're building, in 1–2 sentences. Add "Part of #N" if it belongs to a larger plan.>

## Why
## Goal
## User experience
## Out of scope
## How it works today
## System design
## Key decisions
## Extensibility
## Runtime budget
## Roadmap and workload
## Risks and experiments
## Success criteria
- [ ] **SC1:** <what must work from start to finish>
- [ ] **SC2 (manual):** <what a person must check>
## Open questions
```

Leave out any section that has nothing in it. Don't write "None". Where the project changes what people see, show a sketch or mockup image in **User experience** rather than describing every screen.

## What goes in each section

**Why:** the problem today and who has it, with evidence from the app, code or earlier issues.

**Goal:** what will be possible once the whole project is done.

**User experience:** one or two complete examples, told step by step as the user sees them. Include one where something goes wrong, such as the robot mishearing, because recovering from problems often affects the structure.

**Out of scope:** what people might expect to be included but isn't. For each, say whether it's for later or not planned.

**How it works today:** only what affects this design: what we can reuse, and which current assumptions no longer hold. For example, today's faculties run once per picture, in a fixed order. If the project needs something different, say so plainly, because that's often the hardest part.

**System design:**
- A diagram of the whole system, showing which parts are new, changed and unchanged.
- For each part, its one responsibility, what it takes in and gives out, and what it must not know about. Describe what passes between parts by meaning ("text, with when it was said"), not by its type in the code.
- The complete path through the system for the main example, then for the one that goes wrong.
- Anything that affects several parts: what's remembered, who owns it and for how long; what happens at the same time; what's shared, such as the GPU, Qwen, microphone or speaker, and who gets it first; and what happens if one part is slow, fails or is missing.
- Privacy and safety: what's recorded, stored or sent elsewhere, who can control the robot, and how people can tell when it's sensing them.

Build on the existing structure (senses, brain, effectors, faculties and workspace) unless it doesn't suit the project. If it doesn't, explain what it can't do and suggest the smallest change that fixes it.

**Key decisions:** the choices that would be expensive to change later. For each, give the options, their tradeoffs, our choice and why, and **what would make us reconsider**. Leave out choices that can be made inside a single feature.

**Extensibility:** don't just say it's extensible; test it. Choose two or three changes that are likely, based on the roadmap, open issues or the hardware plan. For example: replacing a model, adding a sense, or moving to the Jetson. Trace each one through the design:

| Likely change | Parts that change | Parts that stay the same |
|---|---|---|

If a likely change affects many parts, improve the structure, or say why we accept that cost. Don't add a layer for a need that nobody expects. Each extra layer costs something now, so name the likely change that justifies it.

**Runtime budget:** memory and response time for the whole system, on the Mac used for development and on the Jetson the robot will use. Include what's already running, and what runs at the same time. For each number, say whether it's measured, published or estimated. Don't treat Mac speeds as Jetson speeds. If it doesn't fit, or nobody knows whether it will, add that to the risks.

**Roadmap and workload:** list the features in build order.

| # | Feature (one functionality each) | Needs | Size | Confidence | Why this size and confidence |
|---|---|---|---|---|---|

- **Start small.** The first feature that isn't an experiment should be the smallest useful version of the project. Make sure each later feature also works without any that come after it.
- **Size** is how much needs to change:
  - **S:** one part, following a pattern the code already has.
  - **M:** several parts, or a new part, dependency or model that fits the current structure.
  - **L:** changes how parts work together. Split it where possible. If it can't be split yet, say what we need to learn first.
- **Confidence** is how much we know, whatever the size:
  - **High:** we've done something similar here.
  - **Medium:** it's been done elsewhere, but not here.
  - **Low:** it depends on something unproven. Put an experiment before it, and update the size afterwards.
- Compare with similar past PRs, and name them.
- Below the table, give the total number of features of each size, what could change it most, and which features could be built at the same time.
- Don't estimate hours or days unless the user asks and there's real data on how long similar work took. If there is, give a range.

Add each feature here, but **don't create its issue yet**. What we learn from the first features often changes the rest. When the user starts designing one, its row gets a link to the new issue.

**Risks and experiments:** what could make us change the design, starting with the most serious. For each, give the cheapest experiment that would settle it, **what result would change the plan**, and when to run it. Run experiments before the features that depend on them.

**Success criteria:** what must work from start to finish once every feature is done. Cover the main example, the one that goes wrong, and the limits in the runtime budget. Describe results, not code. Number them SC1, SC2, … and add `(manual)` to any that need a person to look, listen or use real hardware. Each feature has its own acceptance criteria, so don't repeat those here. Each feature's end-to-end tests check the success criteria it completes, once every feature they need is built.

**Open questions:** for each, give a recommendation, who or what can answer it, and whether it blocks the design or a particular feature.

## Check before asking for approval

- [ ] Every part has one clear responsibility, and it's clear where everything it takes in comes from.
- [ ] Someone can follow both examples through the diagram, including the one that goes wrong.
- [ ] Extensibility is tested with changes that are actually likely, and every new layer is needed for one of them.
- [ ] The features together cover the whole goal, and each success criterion is covered by at least one of them.
- [ ] Each feature is one functionality, and comes after everything it needs.
- [ ] Every low-confidence feature has an experiment before it.
- [ ] No new classes, methods, endpoints or buttons are named.
