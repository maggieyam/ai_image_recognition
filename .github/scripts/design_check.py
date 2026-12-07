"""The steps of the design-check job in .github/workflows/claude-review.yml, one command each.

    get              Get the PR's linked issues (its Development links), its kind, and the warning an earlier
                     run posted. The PR's label gives its kind, and the kind gives the type of issue it links:
                     `enhancement` a Feature (its code design), `bugfix` a Bug, `automations` a Task.
    linked           Check the PR has at least one linked issue.
    one-label        Check the PR has exactly one of the bugfix, enhancement and automations labels.
    one-issue        Check the PR links exactly one issue of its kind.
    approved         Check that issue has the approved label.
    workflow         Check the PR doesn't change the review workflow. Claude's action never runs on a PR
                     that does, so its review would be skipped without saying why.
    remove-warning   Remove the earlier warning.
    post-warning     Post the warning with the reason a check failed, or edit the earlier one, so a PR
                     never has more than one.

The steps pass data on in environment variables: get sets LINKED, KIND, ISSUES, WORKFLOW_CHANGED and WARNING, and a failed check sets REASON.
Tests: python -m pytest .github/scripts
"""

import json
import os
import subprocess
import sys

MARKER = "<!-- claude-review-design-check -->"
WORKFLOW = ".github/workflows/claude-review.yml"
BOT = "github-actions[bot]"


# For each PR label: the type of issue it links, and the review argument.
KINDS = {
    "enhancement": {"type": "Feature", "argument": "design"},
    "bugfix": {"type": "Bug", "argument": "bug"},
    "automations": {"type": "Task", "argument": "automation"},
}


# The checks. Each returns why the PR fails it, or None if it passes.

def check_linked(linked):
    if linked == 0:
        return "it has no linked issue."
    return None


def check_one_label(kind, issues):
    if not kind:
        return ("it needs exactly one of the `bugfix`, `enhancement` and `automations` labels, "
                "so Claude knows how to review it.")
    return None


def check_one_issue(kind, issues):
    if len(issues) != 1:
        return f"it has no design: it must link exactly one {KINDS[kind]['type']} issue, and it links {len(issues)}."
    return None


def check_approved(kind, issues):
    [issue] = issues
    if "approved" not in issue["labels"]:
        return f"its design, {KINDS[kind]['type']} issue #{issue['number']}, isn't `approved`."
    return None


def check_workflow(changed):
    if changed:
        return f"it changes the review workflow (`{WORKFLOW}`), which Claude's action never reviews."
    return None


def pr_kind(pr_labels):
    """The PR's kind, or "" unless it has exactly one of the kind labels."""
    kinds = [label for label in pr_labels if label in KINDS]
    return kinds[0] if len(kinds) == 1 else ""


def issues_of_kind(kind, linked_issues):
    """The linked issues of this kind's type, each as {"number", "labels"}."""
    return [{"number": issue["number"], "labels": [label["name"] for label in issue["labels"]["nodes"]]}
            for issue in linked_issues
            if kind and (issue["issueType"] or {}).get("name") == KINDS[kind]["type"]]


def warning(reason):
    return f"{MARKER}\n⚠️ **Claude can't review this PR:** {reason} It needs a human review."


# GitHub, through the gh command.

def gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def pull_request(repo, pr):
    """The PR's label names, and its linked issues: the Development links, from the sidebar or a keyword."""
    owner, name = repo.split("/")
    result = json.loads(gh("api", "graphql", "-F", f"owner={owner}", "-F", f"name={name}", "-F", f"pr={pr}", "-f", """query=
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


def changed_files(repo, pr):
    pages = json.loads(gh("api", f"repos/{repo}/pulls/{pr}/files", "--paginate", "--slurp"))
    return [file["filename"] for page in pages for file in page]


def earlier_warning(repo, pr):
    pages = json.loads(gh("api", f"repos/{repo}/issues/{pr}/comments", "--paginate", "--slurp"))
    for comment in (comment for page in pages for comment in page):
        if comment["user"]["login"] == BOT and MARKER in comment["body"]:
            return str(comment["id"])
    return ""


def post_comment(repo, pr, body):
    gh("api", f"repos/{repo}/issues/{pr}/comments", "-f", f"body={body}")


def edit_comment(repo, comment, body):
    gh("api", f"repos/{repo}/issues/comments/{comment}", "--method", "PATCH", "-f", f"body={body}")


def delete_comment(repo, comment):
    gh("api", f"repos/{repo}/issues/comments/{comment}", "--method", "DELETE")


# The steps.

def save(file, **values):
    with open(os.environ[file], "a") as f:
        f.writelines(f"{key}={value}\n" for key, value in values.items())


def run_check(check):
    fail_if(check(os.environ["KIND"], json.loads(os.environ["ISSUES"])))


def fail_if(reason):
    if reason:
        print(f"::error::Claude can't review this PR: {reason}")
        save("GITHUB_ENV", REASON=reason)
        sys.exit(1)


def get(repo, pr):
    labels, linked = pull_request(repo, pr)
    kind = pr_kind(labels)
    issues = issues_of_kind(kind, linked)
    save("GITHUB_ENV", LINKED=len(linked), KIND=kind, ISSUES=json.dumps(issues),
         WORKFLOW_CHANGED=str(WORKFLOW in changed_files(repo, pr)).lower(), WARNING=earlier_warning(repo, pr))
    if len(issues) == 1:
        save("GITHUB_OUTPUT", argument=f"{KINDS[kind]['argument']}={issues[0]['number']}")


def remove_warning(repo, pr):
    if os.environ["WARNING"]:
        delete_comment(repo, os.environ["WARNING"])


def post_warning(repo, pr):
    body = warning(os.environ["REASON"])
    if os.environ["WARNING"]:
        edit_comment(repo, os.environ["WARNING"], body)
    else:
        post_comment(repo, pr, body)


STEPS = {
    "get": get,
    "linked": lambda repo, pr: fail_if(check_linked(int(os.environ["LINKED"]))),
    "one-label": lambda repo, pr: run_check(check_one_label),
    "one-issue": lambda repo, pr: run_check(check_one_issue),
    "approved": lambda repo, pr: run_check(check_approved),
    "workflow": lambda repo, pr: fail_if(check_workflow(os.environ["WORKFLOW_CHANGED"] == "true")),
    "remove-warning": remove_warning,
    "post-warning": post_warning,
}

if __name__ == "__main__":
    STEPS[sys.argv[1]](os.environ["GITHUB_REPOSITORY"], os.environ["PR"])
