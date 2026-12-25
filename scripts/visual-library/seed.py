"""Fill the demo tenant through the real API: documents, then real runs
and one conversation.

Usage: STARTIN_API_KEY=... python seed.py <directory with the demo PDFs>
Every run is executed by the agents and the configured model. Nothing is
written to the database directly. Standard library only.
"""

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = os.environ.get("API_URL", "http://127.0.0.1:8000") + "/api/v1"
KEY = os.environ["STARTIN_API_KEY"]
OBJECTIVES = [
    (None, "Using our documents, list the three known risks of the Porto opening. Then have the "
     "analyst rank them by impact in one sentence each, and have the creative write a "
     "two-sentence briefing for the store manager."),
    ("researcher", "Which three requests do customers mention most in the third-quarter "
     "feedback? Answer in at most 60 words."),
    ("analyst", "Check the stock of the Porto store and say in two sentences what is missing "
     "for the opening."),
    ("creative", "Publish an announcement that the Porto store holds a soft opening for "
     "neighbours and suppliers on 5 March 2027."),
    ("developer", "Write a Python function that says whether a green coffee delivery is "
     "accepted: moisture between 10 and 12 percent and a score of at least 84."),
    (None, "Using our documents, explain what happens to a coffee delivery that scores 82 "
     "points, then write a two-sentence notice to the supplier."),
]
# Asked in one conversation: the second question needs the memory of the first.
CONVERSATION = [
    "What is the opening budget of the Porto store, and how is it split? Answer in one sentence.",
    "And which part of it is the largest? Answer in one sentence.",
]


def call(method: str, path: str, data: bytes | None = None, kind: str = "application/json"):
    request = urllib.request.Request(  # noqa: S310 (the operator's own server)
        API + path, data=data, method=method,
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": kind},
    )
    with urllib.request.urlopen(request) as response:  # noqa: S310
        return json.load(response)


def wait(path: str, pending: set[str]) -> dict:
    while (item := call("GET", path))["status"] in pending:
        time.sleep(2)
    return item


def run(objective: str, **options: str) -> None:
    item = call("POST", "/runs", json.dumps({"objective": objective, **options}).encode())
    item = wait(f"/runs/{item['id']}", {"planning", "running", "reviewing"})
    print(f"{item['status']:<10} {objective[:70]}", flush=True)


def main(documents: Path) -> None:
    for file in sorted(documents.glob("*.pdf")):
        query = urllib.parse.urlencode({"filename": file.name})
        item = call("POST", f"/knowledge/documents?{query}", file.read_bytes(), "application/pdf")
        item = wait(f"/knowledge/documents/{item['id']}", {"processing"})
        print(f"{item['status']:<10} {file.name}")
    for agent, objective in OBJECTIVES:
        run(objective, **({"agent": agent} if agent else {}))
    conversation = call("POST", "/conversations")["id"]
    for question in CONVERSATION:
        run(question, agent="researcher", conversation_id=conversation)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
