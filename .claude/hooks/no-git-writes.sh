#!/bin/bash
# Blocks commands that would commit, push, change branches or post to GitHub.
# The implementer and checker agents use it: only the tech-lead agent does those things.
# Claude Code passes the tool call as JSON on stdin. Exiting with 2 blocks it and shows the message to the agent.
cmd=$(python3 -c 'import json, sys; print(json.load(sys.stdin).get("tool_input", {}).get("command", ""))')
s='(^|[;&|(`[:space:]])'
git_writes="${s}git[[:space:]]+(commit|push|merge|rebase|reset|stash|checkout|switch|cherry-pick|revert|tag|branch[[:space:]]+-[dDmM])([[:space:]]|$)"
gh_writes="${s}gh[[:space:]]+(pr[[:space:]]+(create|merge|edit|comment|review|ready|close|reopen)|issue[[:space:]]+(create|edit|comment|close|reopen|delete)|label|secret|release|repo[[:space:]]+(create|edit|delete))([[:space:]]|$)"
gh_api_writes="${s}gh[[:space:]]+api([[:space:]].*)?[[:space:]](-X|--method|-f|-F|--field|--raw-field|--input)([[:space:]=]|$)"
if printf '%s' "$cmd" | grep -Eq "$git_writes|$gh_writes|$gh_api_writes"; then
  echo "Blocked: only the tech-lead agent commits, pushes, changes branches or posts to GitHub. Report what you need instead." >&2
  exit 2
fi
exit 0
