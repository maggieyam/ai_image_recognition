# Rules for Claude

## Never commit data

This repo is public and open source. Datasets we use for research (OASIS, EMOTIC, ...) have their own licenses, and some (EMOTIC) only allow non-commercial research use, so they must never be redistributed through this repo.

- Never commit dataset files: images, annotations, ratings, CSVs, archives (.zip), or anything downloaded from a dataset.
- Never commit anything computed from a dataset, such as cached CLIP vectors or embeddings.
- Never commit trained weights unless the user explicitly approves that specific file.
- Keep all of it in `data/`, which is git-ignored. Scripts download or read datasets from there.
- Before every commit, check `git status` and the staged file list, and unstage anything that is data.

## Commits and pushes

- Never commit or push without the user's explicit permission. Approval to implement something is not approval to commit or push it.
- Implement, then stop so the user can review the change first.
- Exception: when the user asks the `tech-lead` agent (in `.claude/agents/`) to build a feature or handle a PR after its review, that is permission for it to commit to that feature's or PR's branch, push that branch and open a draft PR, once its `code-checker` says the code is OK to push and the data check above passes. It may also reply to and resolve review comments on that PR. The `implementer`, `code-checker` and `review-checker` agents never commit, push or post. The user reviews the change in the PR. It never pushes to `master`, force-pushes or merges.

## Scope

- Do only what was asked.
- Add or suggest something else only if it's shown to be needed: by a requirement (an issue, an acceptance criterion, the user's words) or by evidence (a failing test, a log, a measurement, the code). Name that reason. "It seems complete" or "a template has it" isn't one.

## Writing

Applies to chat replies, issues, comments, PRs and docs.

- Be concise and precise. Cut padding and long sentences, but never cut what's needed to be clear.
- Show a process, workflow or architecture as a diagram or flowchart (Mermaid on GitHub), not as plain text.
- Post a comment only when it adds something the issue or PR body doesn't already say.
- When a test fails, say first whether it's a **code bug** or a **test bug** (or a flaky test), then the evidence.
- **README:** what the app does, and how to install, run and use it. A change edits it only where it would become false, or where users need a new step. How a feature works goes in its issue and the code, not the README. The rules for how the code is organised are in `ARCHITECTURE.md`.
