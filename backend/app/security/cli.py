"""Command line for operators: manage API keys and stop agents.

Run from ``backend/`` (or inside the backend container), with the same
``SQLITE_PATH`` as the server::

    python -m app.security keys create --tenant acme --name alice [--role member]
        [--expires-in-days 90]
    python -m app.security keys list [--tenant acme]
    python -m app.security keys revoke <key id>
    python -m app.security agents suspend <agent> --reason "..." (--tenant acme | --all-tenants)
    python -m app.security agents reinstate <agent> (--tenant acme | --all-tenants)
    python -m app.security agents list
    python -m app.security agents revisions [<agent>]

``create`` prints the new key once; only its hash is stored. ``--role`` is
one of ``viewer``, ``member`` (the default), ``approver`` or ``admin`` (see
:mod:`app.security.rbac`); to change a key's role, create a new key and
revoke the old one. Every change is
recorded in the audit log with the actor ``cli``. Keys are managed here, not
over HTTP, so that a leaked API key can never mint or revoke keys.

``agents suspend`` counts at once in a running server that uses the same
database: the agent starts no more tasks or tool calls, and the result of a
task in progress is not used (see :mod:`app.governance`). ``--all-tenants``
is only possible here, and no tenant can lift it. ``agents list`` shows the
suspensions in force, and ``agents revisions`` every definition the server
was started with, so the revision recorded with a run can be looked up.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TextIO

from app.core.db import SQLiteDatabase
from app.core.tenancy import validate_tenant_id
from app.governance import (
    ALL_TENANTS,
    AgentGovernance,
    AlreadySuspendedError,
    NotSuspendedError,
    SQLiteGovernanceStore,
)

from .api_keys import APIKey, APIKeyStore
from .audit import AuditLog, SQLiteAuditStore
from .rbac import DEFAULT_ROLE, Role

ACTOR = "cli"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.security", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--db", help="SQLite file (default: SQLITE_PATH or data/koreai.db)")
    groups = parser.add_subparsers(dest="group", required=True)
    keys = groups.add_parser("keys", help="manage API keys").add_subparsers(
        dest="command", required=True
    )
    create = keys.add_parser("create", help="create a key and print it once")
    create.add_argument("--tenant", required=True, help="tenant the key acts for")
    create.add_argument("--name", required=True, help="who or what uses the key")
    create.add_argument(
        "--role",
        choices=[role.value for role in Role],
        default=DEFAULT_ROLE.value,
        help=f"what the key may do in its tenant (default: {DEFAULT_ROLE.value})",
    )
    create.add_argument("--expires-in-days", type=int, help="days until the key stops working")
    listing = keys.add_parser("list", help="list keys (never their secret)")
    listing.add_argument("--tenant", help="only the keys of this tenant")
    revoke = keys.add_parser("revoke", help="revoke a key; it stops working at once")
    revoke.add_argument("key_id")

    agents = groups.add_parser("agents", help="suspend or reinstate agents").add_subparsers(
        dest="command", required=True
    )
    suspend = agents.add_parser("suspend", help="stop an agent at once")
    reinstate = agents.add_parser("reinstate", help="lift a suspension")
    for command in (suspend, reinstate):
        command.add_argument("agent")
        scope = command.add_mutually_exclusive_group(required=True)
        scope.add_argument("--tenant", help="for this tenant only")
        scope.add_argument("--all-tenants", action="store_true", help="for every tenant")
    suspend.add_argument("--reason", required=True, help="why (kept, and audited)")
    agents.add_parser("list", help="list the suspensions in force")
    revisions = agents.add_parser("revisions", help="list the definitions agents have run with")
    revisions.add_argument("agent", nargs="?", help="only this agent")
    return parser


def _known_agents() -> list[str]:
    from app.agents import BrowserAgent
    from app.agents.specialists import SPECIALISTS

    return sorted([*(spec.name for spec in SPECIALISTS), BrowserAgent.name])


def _agents(args: argparse.Namespace, db: SQLiteDatabase, out: TextIO) -> int:
    store = SQLiteGovernanceStore(db)
    if args.command == "list":
        print(f"{'agent':<12} {'tenant':<20} {'since':<17} {'by':<18} reason", file=out)
        for s in store.suspensions():
            tenant = "(all tenants)" if s.scope == ALL_TENANTS else s.scope
            since = s.suspended_at.strftime("%Y-%m-%d %H:%M")
            print(
                f"{s.agent:<12} {tenant:<20} {since:<17} {s.suspended_by:<18} {s.reason}", file=out
            )
        return 0
    if args.command == "revisions":
        for r in store.revisions(args.agent):
            seen = r.first_seen_at.strftime("%Y-%m-%d %H:%M")
            print(f"{r.agent} {r.revision} version {r.version}, first seen {seen}", file=out)
            print(f"  {r.definition}", file=out)
        return 0
    if args.agent not in (known := _known_agents()):
        # A typo must not look like a stopped agent.
        print(f"error: no agent {args.agent!r} (agents: {', '.join(known)})", file=sys.stderr)
        return 2
    governance = AgentGovernance(store, audit=AuditLog(SQLiteAuditStore(db)))
    where = "every tenant" if args.all_tenants else f"tenant {args.tenant}"
    try:
        scope = ALL_TENANTS if args.all_tenants else validate_tenant_id(args.tenant)
        if args.command == "suspend":
            governance.suspend(args.agent, scope=scope, reason=args.reason, actor=ACTOR)
            print(f"Suspended agent {args.agent} for {where}.", file=out)
        else:
            governance.reinstate(args.agent, scope=scope, actor=ACTOR)
            print(f"Reinstated agent {args.agent} for {where}.", file=out)
            left = governance.suspensions(args.agent, None if args.all_tenants else scope)
            if left:
                print("It is still suspended for every tenant.", file=out)
    except AlreadySuspendedError:
        print(f"Agent {args.agent} was already suspended for {where}.", file=out)
    except NotSuspendedError:
        print(f"error: agent {args.agent} is not suspended for {where}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def _row(key: APIKey, now: datetime) -> str:
    def day(value: datetime | None) -> str:
        return value.strftime("%Y-%m-%d %H:%M") if value else "-"

    return (
        f"{key.id}  {key.tenant_id:<20} {key.role.value:<9}{key.state(now):<8} "
        f"{day(key.created_at):<17} "
        f"{day(key.expires_at):<17} {day(key.last_used_at):<17} {key.name}"
    )


def run(argv: Sequence[str] | None = None, *, out: TextIO = sys.stdout) -> int:
    args = _parser().parse_args(argv)
    if args.db is None:
        from app.core.config import Settings

        args.db = Settings().sqlite_path
    db = SQLiteDatabase(args.db)
    try:
        if args.group == "agents":
            return _agents(args, db, out)
        store = APIKeyStore(db)
        audit = AuditLog(SQLiteAuditStore(db))
        now = datetime.now(UTC)
        if args.command == "create":
            expires = None
            if args.expires_in_days is not None:
                if args.expires_in_days < 1:
                    print("error: --expires-in-days must be at least 1", file=sys.stderr)
                    return 2
                expires = now + timedelta(days=args.expires_in_days)
            try:
                issued = store.create(
                    args.tenant, args.name, role=args.role, expires_at=expires, created_by=ACTOR
                )
            except ValueError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            audit.record(
                "api_key.created",
                actor=ACTOR,
                tenant_id=issued.key.tenant_id,
                target_type="api_key",
                target_id=issued.key.id,
                details={
                    "name": issued.key.name,
                    "role": issued.key.role.value,
                    "expires_at": str(expires) if expires else None,
                },
            )
            print(
                f"Created {issued.key.role.value} key {issued.key.id} "
                f"for tenant {issued.key.tenant_id}.",
                file=out,
            )
            print("Store it now: it is not shown again.", file=out)
            print(issued.token, file=out)
            return 0
        if args.command == "list":
            print(
                f"{'id':<12}  {'tenant':<20} {'role':<9}{'state':<8} {'created':<17} "
                f"{'expires':<17} "
                f"{'last used':<17} name",
                file=out,
            )
            for key in store.list(tenant_id=args.tenant):
                print(_row(key, now), file=out)
            return 0
        before = store.get(args.key_id)
        if before is None:
            print(f"error: no key {args.key_id!r}", file=sys.stderr)
            return 1
        if before.revoked_at is not None:
            print(f"Key {before.id} was already revoked.", file=out)
            return 0
        key = store.revoke(args.key_id) or before
        audit.record(
            "api_key.revoked",
            actor=ACTOR,
            tenant_id=key.tenant_id,
            target_type="api_key",
            target_id=key.id,
            details={"name": key.name},
        )
        print(f"Revoked key {key.id} ({key.name}, tenant {key.tenant_id}).", file=out)
        return 0
    finally:
        db.close()
