"""
How often the app picks the right tool for a typed message sent with pictures
(issue #96): "describe", or "guide" for anything else. A model evaluation, not
a test: it reports scores and needs the running app with its models, so
neither pytest nor CI runs it.

Each message is sent to the running app's /chat, RUNS times, with the same 2
pictures. The pick is read from the answer: "replies" is describe, "reply" is
guide. An answer that's an error stops the run, and nothing is saved.

Run it on the Mac, from the repo's folder, with the app running
(`python app.py`, with its usual settings):

    pip install requests
    python -m evals.tool_picking

It needs, in data/ (git-ignored: never commit them):

- data/evals/tool-picking-messages.json: a list of messages, each
  {"text": "...", "tool": "describe" or "guide", "hard": true or false}. The
  repo's owner checks the labels before the first run.
- data/e2e/pictures-to-story-ideas/: the end-to-end test's 2 pictures.

The app keeps an episode for each picture, as it does for any, so only the
first message waits for them to be described. E2E_URL changes the app's
address (http://127.0.0.1:8000). It prints the results, and saves them in
data/evals/.
"""
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parents[1]
DATA_DIR = REPO / "data"
MESSAGES = DATA_DIR / "evals" / "tool-picking-messages.json"
PICTURES = DATA_DIR / "e2e" / "pictures-to-story-ideas"
URL = os.environ.get("E2E_URL", "http://127.0.0.1:8000")

RUNS = 3  # times each message is sent
PASS_SHARE = 0.9  # of all picks
SECONDS = 600  # for one answer: the first waits for both pictures to be described


def pick(text, pictures):
    """The tool the running app picks for `text` sent with `pictures`, each as (name, bytes)."""
    files = [("file", picture) for picture in pictures]
    ids = [hashlib.sha256(content).hexdigest() for _, content in pictures]
    answer = requests.post(f"{URL}/chat", data={"text": text, "id": ids}, files=files, timeout=SECONDS)
    if not answer.ok:
        raise SystemExit(f"The app answered {text!r} with error {answer.status_code}: {answer.text} No results saved.")
    return "describe" if "replies" in answer.json() else "guide"


def count(results):
    """(right picks, all picks) in the results: [(message, [pick, ...]), ...]."""
    return sum(picks.count(message["tool"]) for message, picks in results), sum(len(picks) for _, picks in results)


def report(results):
    right, total = count(results)
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=REPO, capture_output=True, text=True)
    rows = [("All", results), ("Hard cases", [r for r in results if r[0]["hard"]])]
    return "\n".join([
        "# Which tool the app picks for a typed message sent with pictures",
        "",
        f"Made by `python -m evals.tool_picking` on {datetime.now():%Y-%m-%d %H:%M}, at git commit "
        f"{commit.stdout.strip() or 'unknown'}. Each message was sent {RUNS} times.",
        "",
        f"**{'Passed' if right >= PASS_SHARE * total else 'Failed'}**: it passes when at least {PASS_SHARE:.0%} of "
        "all picks are right.",
        "",
        "| Messages | Right picks | Of | Share |",
        "|---|---|---|---|",
        *(f"| {name} | {good} | {of} | {good / of:.1%} |" for name, some in rows for good, of in [count(some)]),
        "",
        "| Message | Hard | Right tool | Picks |",
        "|---|---|---|---|",
        *(f"| {message['text']} | {'yes' if message['hard'] else ''} | {message['tool']} | {', '.join(picks)} |"
          for message, picks in results),
    ]) + "\n"


def main():
    paths = sorted(p for p in PICTURES.glob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})[:2]
    if len(paths) < 2 or not MESSAGES.exists():
        raise SystemExit(f"This needs {MESSAGES} and 2 pictures in {PICTURES}.")
    pictures = [(path.name, path.read_bytes()) for path in paths]
    messages = json.loads(MESSAGES.read_text())
    results = [(message, [pick(message["text"], pictures) for _ in range(RUNS)]) for message in messages]
    scores = report(results)
    print(scores)
    out = DATA_DIR / "evals" / f"tool-picking-{datetime.now():%Y-%m-%d-%H%M}.md"
    out.write_text(scores)
    print(f"Saved to {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
