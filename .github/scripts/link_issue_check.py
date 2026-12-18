"""The steps of the link-issue-check job in .github/workflows/claude-review.yml, one command each.

    get              Get the PR's linked issues (its Development links), its kind, and the warning an earlier
                     run posted. The PR's label gives its kind, and the kind gives the issue it links:
                     `enhancement` a Feature (its code design), `bugfix` a Bug, and `automations`, `refactor` or
                     `test` a Task with that same label.
    linked           Check the PR has at least one linked issue.
    one-label        Check the PR has exactly one of the bugfix, enhancement, automations, refactor and test labels.
    one-issue        Check the PR links exactly one issue of its kind.
    approved         Check that issue has the approved label.
    remove-warning   Remove the earlier warning.
    post-warning     Post the warning with the reason a check failed, or edit the earlier one.

The steps pass data on in environment variables: get sets LINKED, KIND, ISSUES and WARNING, and a failed check sets REASON.
Tests: python -m pytest .github/scripts
"""

import json
import os
import sys

import check_steps

MARKER = "<!-- claude-review-link-issue-check -->"

# For each PR label: the type of issue it links, the label that issue must also have, and the review argument.
KINDS = {
    "enhancement": {"type": "Feature", "label": None, "argument": "design"},
    "bugfix": {"type": "Bug", "label": None, "argument": "bug"},
    "automations": {"type": "Task", "label": "automations", "argument": "automation"},
    "refactor": {"type": "Task", "label": "refactor", "argument": "refactor"},
    "test": {"type": "Task", "label": "test", "argument": "test"},
}


def issue_name(kind):
    """The issue a PR of this kind links, as in "Task issue labelled `test`"."""
    name = f"{KINDS[kind]['type']} issue"
    return f"{name} labelled `{KINDS[kind]['label']}`" if KINDS[kind]["label"] else name


# The checks. Each returns why the PR fails it, or None if it passes.

def check_linked(linked):
    if linked == 0:
        return "it has no linked issue."
    return None


def check_one_label(kind, issues):
    if not kind:
        return ("it needs exactly one of the `bugfix`, `enhancement`, `automations`, `refactor` and `test` labels, "
                "so Claude knows how to review it.")
    return None


def check_one_issue(kind, issues):
    if len(issues) != 1:
        return f"it has no design: it must link exactly one {issue_name(kind)}, and it links {len(issues)}."
    return None


def check_approved(kind, issues):
    [issue] = issues
    if "approved" not in issue["labels"]:
        return f"its design, {KINDS[kind]['type']} issue #{issue['number']}, isn't `approved`."
    return None


def pr_kind(pr_labels):
    """The PR's kind, or "" unless it has exactly one of the kind labels."""
    kinds = [label for label in pr_labels if label in KINDS]
    return kinds[0] if len(kinds) == 1 else ""


def issues_of_kind(kind, linked_issues):
    """The linked issues of this kind's type, and with its label if it has one, each as {"number", "labels"}."""
    if not kind:
        return []
    issues = [{"number": issue["number"], "labels": [label["name"] for label in issue["labels"]["nodes"]]}
              for issue in linked_issues if (issue["issueType"] or {}).get("name") == KINDS[kind]["type"]]
    return [issue for issue in issues if not KINDS[kind]["label"] or KINDS[kind]["label"] in issue["labels"]]


# GitHub.

def pull_request(repo, pr):
    """The PR's label names, and its linked issues: the Development links, from the sidebar or a keyword."""
    owner, name = repo.split("/")
    result = json.loads(check_steps.gh("api", "graphql", "-F", f"owner={owner}", "-F", f"name={name}", "-F", f"pr={pr}", "-f", """query=
        query($owner: String!, $name: String!, $pr: Int!) {
          repository(owner: $owner, name: $name) {
            pullRequest(number: $pr) {
              labels(first: 100) { nodes { name } }
              closingIssuesReferences(first: 50) {
                nodes { number issueType { name } labels(first: 100) { nodes { name } } }
              }
            }
          }
        }"""))
    pr = result["data"]["repository"]["pullRequest"]
    return [label["name"] for label in pr["labels"]["nodes"]], pr["closingIssuesReferences"]["nodes"]


# The steps.

def run_check(check):
    check_steps.fail_if(check(os.environ["KIND"], json.loads(os.environ["ISSUES"])))


def get(repo, pr):
    labels, linked = pull_request(repo, pr)
    kind = pr_kind(labels)
    issues = issues_of_kind(kind, linked)
    check_steps.save("GITHUB_ENV", LINKED=len(linked), KIND=kind, ISSUES=json.dumps(issues),
                     WARNING=check_steps.earlier_warning(repo, pr, MARKER))
    if len(issues) == 1:
        check_steps.save("GITHUB_OUTPUT", argument=f"{KINDS[kind]['argument']}={issues[0]['number']}")


STEPS = {
    "get": get,
    "linked": lambda repo, pr: check_steps.fail_if(check_linked(int(os.environ["LINKED"]))),
    "one-label": lambda repo, pr: run_check(check_one_label),
    "one-issue": lambda repo, pr: run_check(check_one_issue),
    "approved": lambda repo, pr: run_check(check_approved),
    "remove-warning": lambda repo, pr: check_steps.remove_warning(repo),
    "post-warning": lambda repo, pr: check_steps.post_warning(repo, pr, MARKER),
}

if __name__ == "__main__":
    STEPS[sys.argv[1]](os.environ["GITHUB_REPOSITORY"], os.environ["PR"])
