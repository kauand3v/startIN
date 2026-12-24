"""Slack as an entry point: mention the app with an objective, get the result in the thread.

For an ``app_mention`` event in one of ``SLACK_ALLOWED_CHANNELS``, the
handler removes the mention, starts a run with the rest of the message as
the objective (for ``SLACK_TENANT_ID``, if set), acknowledges in the thread
and posts the result there when the run finishes, or says that it paused
for a person. Where to answer is kept with the run, so the answer still
arrives when the server restarted meanwhile (with ``MEMORY_ENABLED``). The
objective goes
through the same checks as any other (Guardian, ``RUNS_API_MAX_ACTIVE``,
``RUNS_MAX_ACTIVE_PER_TENANT``), and the run records the Slack user who
started it (``created_by: slack:<user id>``).

Ignored: other event types, messages from bots (including this app),
edits and other subtypes, channels outside the allowlist, and events
already handled (Slack retries deliveries; the run also records the event
that started it, so a delivery repeated after a restart starts nothing).
"""

from __future__ import annotations

import logging
import re
from collections import OrderedDict
from typing import Any

from app.orchestration import Orchestrator, Run

from .client import SlackClient, SlackError
from .config import SlackSettings
from .messages import run_reply

logger = logging.getLogger(__name__)

#: ``Run.reply_to["kind"]`` of the runs this module answers.
REPLY_KIND = "slack"

_MENTION = re.compile(r"<@([A-Z0-9]+)(?:\|[^>]*)?>")
HELP_TEXT = (
    "Mention me with an objective, for example: @KoreAI summarise the deadlines in the notice."
)
BUSY_TEXT = "Too many runs are in progress. Please try again in a few minutes."


class SlackEventHandler:
    def __init__(
        self,
        settings: SlackSettings,
        client: SlackClient,
        orchestrator: Orchestrator,
        *,
        max_active_runs: int,
        max_active_runs_per_tenant: int | None = None,
        remember_events: int = 1_000,
    ):
        self.settings = settings
        self.client = client
        self.orchestrator = orchestrator
        self.max_active_runs = max_active_runs
        self.max_active_runs_per_tenant = max_active_runs_per_tenant
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._remember = remember_events
        orchestrator.add_listener(self._answer)

    def _first_time(self, event_id: str | None) -> bool:
        if not event_id:
            return True
        if event_id in self._seen:
            return False
        self._seen[event_id] = None
        while len(self._seen) > self._remember:
            self._seen.popitem(last=False)
        return True

    async def _answer(self, run: Run) -> None:
        """Post the result of a run started from Slack, or that it paused."""
        to = run.reply_to or {}
        if to.get("kind") == REPLY_KIND and to.get("channel"):
            await self._say(to["channel"], to.get("thread_ts"), run_reply(run))

    async def process(self, payload: dict[str, Any]) -> None:
        """Handle one ``event_callback`` payload (already verified)."""
        if payload.get("type") != "event_callback":
            return
        event = payload.get("event")
        if not isinstance(event, dict) or event.get("type") != "app_mention":
            return
        if not self._first_time(payload.get("event_id")):
            logger.info("slack event already handled event_id=%s", payload.get("event_id"))
            return
        bot_user = _bot_user(payload)
        user, channel = event.get("user"), event.get("channel")
        if event.get("bot_id") or event.get("subtype") or not user or user == bot_user:
            return
        if not isinstance(channel, str) or not self.settings.is_allowed_channel(channel):
            logger.info("slack mention ignored: channel not allowed channel=%s", channel)
            return
        thread_ts = event.get("thread_ts") or event.get("ts")
        objective = _strip_mentions(str(event.get("text", "")), bot_user)
        if not objective:
            await self._say(channel, thread_ts, HELP_TEXT)
            return
        per_tenant = self.max_active_runs_per_tenant
        if (
            not self.orchestrator.accepting
            or self.orchestrator.active_runs >= self.max_active_runs
            or (
                per_tenant is not None
                and self.orchestrator.active_runs_for(self.settings.tenant_id) >= per_tenant
            )
        ):
            await self._say(channel, thread_ts, BUSY_TEXT)
            return

        event_id = payload.get("event_id")
        request_key = f"slack:{event_id}" if event_id else None
        if request_key and self.orchestrator.store.find_request(request_key) is not None:
            logger.info("slack event already handled event_id=%s", event_id)
            return
        reply_to = {"kind": REPLY_KIND, "channel": channel}
        if thread_ts:
            reply_to["thread_ts"] = str(thread_ts)
        try:
            run = self.orchestrator.submit(
                objective,
                tenant_id=self.settings.tenant_id,
                actor=f"slack:{user}",
                reply_to=reply_to,
                request_key=request_key,
            )
        except ValueError as exc:
            await self._say(channel, thread_ts, f"Could not start a run: {exc}")
            return
        logger.info("slack run started run_id=%s channel=%s user=%s", run.id, channel, user)
        if run.finished:  # blocked by the Guardian before it started
            await self._answer(run)
        else:
            await self._say(channel, thread_ts, f"Working on it. _Run `{run.id}`_")

    async def _say(self, channel: str, thread_ts: str | None, text: str) -> None:
        try:
            await self.client.post_message(channel, text, thread_ts=thread_ts)
        except SlackError as exc:
            logger.warning("slack reply failed channel=%s error=%s", channel, exc.code)


def _bot_user(payload: dict[str, Any]) -> str | None:
    for item in payload.get("authorizations") or []:
        if isinstance(item, dict) and item.get("is_bot") and item.get("user_id"):
            return str(item["user_id"])
    return None


def _strip_mentions(text: str, bot_user: str | None) -> str:
    """The objective: the message without the app's mention, Slack escapes undone."""
    if bot_user:
        text = _MENTION.sub(lambda m: "" if m.group(1) == bot_user else m.group(0), text)
    else:
        text = _MENTION.sub("", text, count=1)
    text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    return " ".join(text.split())
