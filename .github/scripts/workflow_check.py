"""The steps of the workflow-check job in .github/workflows/claude-review.yml, one command each.

Claude's action never runs on a PR that changes the review workflow, yet its step still shows success.
This job fails visibly instead, and its warning says why.

    get              Get whether the PR changes the review workflow, and the warning an earlier run posted.
    unchanged        Check the PR doesn't change it.
    remove-warning   Remove the earlier warning.
    post-warning     Post the warning with the reason, or edit the earlier one.

The steps pass data on in environment variables: get sets CHANGED and WARNING, and a failed check sets REASON.
Tests: python -m pytest .github/scripts
"""

import json
import os
import sys

import check_steps

MARKER = "<!-- claude-review-workflow-check -->"
WORKFLOW = ".github/workflows/claude-review.yml"


def check_unchanged(changed):
    """Why the PR fails, or None if it passes."""
    if changed:
        return f"it changes the review workflow (`{WORKFLOW}`), which Claude's action never reviews."
    return None


def changed_files(repo, pr):
    pages = json.loads(check_steps.gh("api", f"repos/{repo}/pulls/{pr}/files", "--paginate", "--slurp"))
    return [file["filename"] for page in pages for file in page]


def get(repo, pr):
    check_steps.save("GITHUB_ENV", CHANGED=str(WORKFLOW in changed_files(repo, pr)).lower(),
                     WARNING=check_steps.earlier_warning(repo, pr, MARKER))


STEPS = {
    "get": get,
    "unchanged": lambda repo, pr: check_steps.fail_if(check_unchanged(os.environ["CHANGED"] == "true")),
    "remove-warning": lambda repo, pr: check_steps.remove_warning(repo),
    "post-warning": lambda repo, pr: check_steps.post_warning(repo, pr, MARKER),
}

if __name__ == "__main__":
    STEPS[sys.argv[1]](os.environ["GITHUB_REPOSITORY"], os.environ["PR"])
