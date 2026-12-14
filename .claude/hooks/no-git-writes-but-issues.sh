#!/bin/bash
# Blocks commands that would commit, push, change branches or act on pull requests.
# The design-lead agent uses it: it posts design issues, but never changes code or branches.
# Claude Code passes the tool call as JSON on stdin. Exiting with 2 blocks it and shows the message to the agent.
cmd=$(python3 -c 'import json, sys; print(json.load(sys.stdin).get("tool_input", {}).get("command", ""))')
s='(^|[;&|(`[:space:]])'
git_writes="${s}git[[:space:]]+(commit|push|merge|rebase|reset|stash|checkout|switch|cherry-pick|revert|tag|branch[[:space:]]+-[dDmM])([[:space:]]|$)"
gh_writes="${s}gh[[:space:]]+(pr[[:space:]]+(create|merge|edit|comment|review|ready|close|reopen)|issue[[:space:]]+(close|reopen|delete)|secret|release|repo[[:space:]]+(create|edit|delete))([[:space:]]|$)"
if printf '%s' "$cmd" | grep -Eq "$git_writes|$gh_writes"; then
  echo "Blocked: the design lead only posts and edits design issues. It never commits, pushes, changes branches or acts on pull requests." >&2
  exit 2
fi
exit 0
