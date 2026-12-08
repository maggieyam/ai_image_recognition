"""What every check job in .github/workflows/claude-review.yml shares: running gh, passing values between
steps, failing a step with its reason, and the one warning comment each job keeps on a PR.

Each job finds its own warning by its own marker, so jobs never touch each other's comment. A later failure
edits the warning, and a pass deletes it, so a PR never has more than one warning from the same job.
"""

import json
import os
import subprocess
import sys

BOT = "github-actions[bot]"


def warning(marker, reason):
    return f"{marker}\n⚠️ **Claude can't review this PR:** {reason} It needs a human review."


# GitHub, through the gh command.

def gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def earlier_warning(repo, pr, marker):
    pages = json.loads(gh("api", f"repos/{repo}/issues/{pr}/comments", "--paginate", "--slurp"))
    for comment in (comment for page in pages for comment in page):
        if comment["user"]["login"] == BOT and marker in comment["body"]:
            return str(comment["id"])
    return ""


def post_comment(repo, pr, body):
    gh("api", f"repos/{repo}/issues/{pr}/comments", "-f", f"body={body}")


def edit_comment(repo, comment, body):
    gh("api", f"repos/{repo}/issues/comments/{comment}", "--method", "PATCH", "-f", f"body={body}")


def delete_comment(repo, comment):
    gh("api", f"repos/{repo}/issues/comments/{comment}", "--method", "DELETE")


# Steps.

def save(file, **values):
    with open(os.environ[file], "a") as f:
        f.writelines(f"{key}={value}\n" for key, value in values.items())


def fail_if(reason):
    if reason:
        print(f"::error::Claude can't review this PR: {reason}")
        save("GITHUB_ENV", REASON=reason)
        sys.exit(1)


def remove_warning(repo):
    if os.environ["WARNING"]:
        delete_comment(repo, os.environ["WARNING"])


def post_warning(repo, pr, marker):
    body = warning(marker, os.environ["REASON"])
    if os.environ["WARNING"]:
        edit_comment(repo, os.environ["WARNING"], body)
    else:
        post_comment(repo, pr, body)
