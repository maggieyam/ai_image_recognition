"""The steps of the design-check job in .github/workflows/claude-review.yml, one command each.

    get              Get the [Code Design] issues the PR closes, and the warning an earlier run posted.
    one-design       Check the PR closes exactly one code design.
    approved         Check the code design has the approved label.
    remove-warning   Remove the earlier warning.
    post-warning     Post the warning with the reason a check failed, or edit the earlier one.

The steps pass data on in environment variables: get sets DESIGNS and WARNING, and a failed check sets REASON.
Tests: python -m pytest .github/scripts
"""

import json
import os
import subprocess
import sys

MARKER = "<!-- claude-review-design-check -->"
BOT = "github-actions[bot]"


# The checks. Each returns why the PR fails it, or None if it passes.

def check_one_design(designs):
    if len(designs) != 1:
        return f"it must close exactly one `[Code Design]` issue, and it closes {len(designs)}."
    return None


def check_approved(designs):
    [design] = designs
    if "approved" not in design["labels"]:
        return f"code design #{design['number']} doesn't have the `approved` label."
    return None


def code_designs(closed_issues):
    """Only the [Code Design] issues, each as {"number", "labels"}."""
    return [{"number": issue["number"], "labels": [label["name"] for label in issue["labels"]["nodes"]]}
            for issue in closed_issues if issue["title"].startswith("[Code Design]")]


def warning(reason):
    return f"{MARKER}\n⚠️ **Claude didn't review this PR:** {reason} A person has to review it."


# GitHub, through the gh command.

def gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def closed_issues(repo, pr):
    owner, name = repo.split("/")
    result = json.loads(gh("api", "graphql", "-F", f"owner={owner}", "-F", f"name={name}", "-F", f"pr={pr}", "-f", """query=
        query($owner: String!, $name: String!, $pr: Int!) {
          repository(owner: $owner, name: $name) {
            pullRequest(number: $pr) {
              closingIssuesReferences(first: 50) { nodes { number title labels(first: 100) { nodes { name } } } }
            }
          }
        }"""))
    return result["data"]["repository"]["pullRequest"]["closingIssuesReferences"]["nodes"]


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
    reason = check(json.loads(os.environ["DESIGNS"]))
    if reason:
        print(f"::error::Claude didn't review this PR: {reason}")
        save("GITHUB_ENV", REASON=reason)
        sys.exit(1)


def get(repo, pr):
    designs = code_designs(closed_issues(repo, pr))
    save("GITHUB_ENV", DESIGNS=json.dumps(designs), WARNING=earlier_warning(repo, pr))
    if len(designs) == 1:
        save("GITHUB_OUTPUT", design=designs[0]["number"])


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
    "one-design": lambda repo, pr: run_check(check_one_design),
    "approved": lambda repo, pr: run_check(check_approved),
    "remove-warning": remove_warning,
    "post-warning": post_warning,
}

if __name__ == "__main__":
    STEPS[sys.argv[1]](os.environ["GITHUB_REPOSITORY"], os.environ["PR"])
