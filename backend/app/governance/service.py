"""Decides, each time an agent is about to do something, whether it may.

:class:`AgentGovernance` answers from the agent's definition
(:mod:`.definitions`) and the suspensions (:mod:`.store`). Nothing is decided
once and remembered: a suspension or an expiry counts from the next check on.
The checks are made

- when a run starts and when it is planned (:meth:`check_agent`, by the runs
  API and the orchestrator): only agents that may work are offered;
- when a task starts, before each retry and when the agent is done
  (:meth:`check_agent`): a run in progress does not outlive a suspension;
- at every tool call, and again when a human approves one that was held
  (:meth:`check_call`, by the tool executor);
- when the platform hands an agent documents, conversation messages or images
  (:meth:`allows_data`).

**Suspension** is the kill switch. It needs no definitions file. An
administrator of a tenant suspends an agent for that tenant (HTTP), the
operator for one tenant or all of them (command line), and a tenant cannot
lift the operator's. If the suspensions cannot be read, no agent works.

Decisions carry a code for the audit trail (:data:`DENIAL_CODES`) and a
reason that names no allowed value, so a model cannot learn from a refusal
what to ask for instead.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Mapping
from datetime import UTC, datetime
from typing import Any

from app.core.tenancy import validate_tenant_id
from app.security.audit import AuditLog, AuditOutcome
from app.security.secrets import redact
from app.tools.base import Tool
from app.tools.policy import ALLOWED, AgentIdentity, PolicyDecision
from app.tools.registry import ToolPermissions, ToolRegistry

from .definitions import AgentDefinition, AgentDefinitions, DataScope, ToolGrant
from .store import ALL_TENANTS, Revision, SQLiteGovernanceStore, Suspension

logger = logging.getLogger(__name__)

MAX_REASON_CHARS = 500

#: Code of each refusal -> what it means.
DENIAL_CODES = {
    "agent_suspended": "the agent is suspended for the tenant or for everyone",
    "agent_not_registered": "the agent registry does not define the agent",
    "agent_expired": "the agent's registration expired",
    "agent_environment": "the agent is not registered for this environment",
    "policy_unavailable": "the suspensions could not be read, so nothing is allowed",
    "tool_not_granted": "no grant of the agent covers the tool",
    "tool_risk": "the tool is riskier than the agent's max_risk",
    "grant_expired": "the grants that cover the tool expired",
    "argument_not_allowed": "an argument has a value no grant allows",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _denied(code: str, reason: str) -> PolicyDecision:
    return PolicyDecision(allowed=False, code=code, reason=reason)


class AlreadySuspendedError(RuntimeError):
    """The agent is suspended in that scope already."""


class NotSuspendedError(RuntimeError):
    """The agent is not suspended in that scope."""


class AgentGovernance:
    """The policy of every agent: see the module's description.

    ``definitions`` is ``None`` without a registry file: then only
    suspensions limit the agents here.
    """

    def __init__(
        self,
        store: SQLiteGovernanceStore,
        definitions: AgentDefinitions | None = None,
        *,
        environment: str = "development",
        audit: AuditLog | None = None,
        clock: Callable[[], datetime] = _now,
    ):
        self.store = store
        self.definitions = definitions
        self.environment = environment
        self.audit = audit
        self._clock = clock
        self._identities = {
            name: definition.identity()
            for name, definition in (definitions.agents if definitions else {}).items()
        }

    # -- identity ----------------------------------------------------------------

    @property
    def enforced(self) -> bool:
        """Whether there is a registry, so agents outside it are refused."""
        return self.definitions is not None

    def definition(self, agent: str) -> AgentDefinition | None:
        """The registration of ``agent``, if any."""
        return self.definitions.get(agent) if self.definitions is not None else None

    def identity(self, agent: str) -> AgentIdentity | None:
        return self._identities.get(agent)

    def register(
        self,
        agents: Collection[str],
        registry: ToolRegistry | None = None,
        permissions: ToolPermissions | None = None,
    ) -> None:
        """At startup: check the definitions against what is configured, and
        record the ones not seen before (audited as ``agent.registered``)."""
        if self.definitions is None:
            return
        self.definitions.validate_against(agents, registry, permissions)
        now = self._clock()
        for name, definition in self.definitions.agents.items():
            identity = self._identities[name]
            known = {r.version for r in self.store.revisions(name)}
            is_new = self.store.add_revision(
                Revision(
                    agent=name,
                    revision=identity.revision,
                    version=identity.version,
                    definition=definition.canonical(),
                    first_seen_at=now,
                )
            )
            if is_new:
                reused = identity.version in known
                if reused:
                    logger.warning(
                        "agent definition changed without a new version agent=%s version=%s",
                        name,
                        identity.version,
                    )
                self._audit(
                    "agent.registered",
                    actor="system",
                    agent=name,
                    details={
                        "version": identity.version,
                        "revision": identity.revision,
                        "owner": definition.owner,
                        "organization": definition.organization,
                        "version_reused": reused,
                    },
                )
            if not (decision := self._check_definition(name)).allowed:
                logger.warning("agent will not run agent=%s reason=%s", name, decision.code)
        if missing := sorted(set(agents) - set(self.definitions.agents)):
            logger.info("agents not in the registry will not run agents=%s", ",".join(missing))

    # -- decisions ---------------------------------------------------------------

    def check_agent(self, agent: str, tenant_id: str | None) -> PolicyDecision:
        """Whether ``agent`` may work for ``tenant_id``, now."""
        try:
            suspended = bool(self.suspensions(agent, tenant_id))
        except Exception:
            logger.exception("agent suspensions could not be read: refusing agent=%s", agent)
            return _denied("policy_unavailable", "cannot be used: its policy could not be read")
        if suspended:
            return _denied("agent_suspended", "is suspended")
        return self._check_definition(agent)

    def _check_definition(self, agent: str) -> PolicyDecision:
        if self.definitions is None:
            return ALLOWED
        definition = self.definitions.get(agent)
        if definition is None:
            return _denied("agent_not_registered", "is not in the agent registry")
        if self.environment not in definition.environments:
            return _denied(
                "agent_environment", f"is not registered for the {self.environment} environment"
            )
        if definition.expired(self._clock()):
            return _denied("agent_expired", "has an expired registration")
        return ALLOWED

    def check_tool(self, agent: str, tool: Tool, tenant_id: str | None) -> PolicyDecision:
        """Whether ``agent`` may use ``tool`` with at least some arguments."""
        return self._decide(agent, tool, None, tenant_id)

    def check_call(
        self, agent: str, tool: Tool, arguments: Mapping[str, Any], tenant_id: str | None
    ) -> PolicyDecision:
        return self._decide(agent, tool, arguments, tenant_id)

    def _decide(
        self, agent: str, tool: Tool, arguments: Mapping[str, Any] | None, tenant_id: str | None
    ) -> PolicyDecision:
        decision = self.check_agent(agent, tenant_id)
        if not decision.allowed:
            return _denied(decision.code or "", f"agent {agent!r} {decision.reason}")
        return self.check_grants(agent, tool, arguments)

    def check_grants(
        self, agent: str, tool: Tool, arguments: Mapping[str, Any] | None = None
    ) -> PolicyDecision:
        """What the grants of ``agent`` say of ``tool``, whether or not the
        agent may work now. Without ``arguments``: whether some are allowed."""
        if self.definitions is None:  # no registry: the tools file decides alone
            return ALLOWED
        definition = self.definitions.get(agent)
        if definition is None:
            return _denied("agent_not_registered", "the agent is not in the agent registry")
        covering = [grant for grant in definition.grants if grant.covers(tool.name)]
        if not covering:
            return _denied("tool_not_granted", "the agent's registration does not grant it")
        if not definition.within_risk(tool):
            return _denied("tool_risk", "it is above the risk the agent is registered for")
        now = self._clock()
        live = [grant for grant in covering if not grant.expired(now)]
        if not live:
            return _denied("grant_expired", "the agent's grant for it expired")
        if arguments is not None:
            refused: str | None = None
            matching: list[ToolGrant] = []
            for grant in live:
                name = grant.refused_argument(arguments)
                if name is None:
                    matching.append(grant)
                else:
                    refused = refused or name
            if not matching:
                return _denied(
                    "argument_not_allowed",
                    f"the agent may not call it with this value of {refused!r}",
                )
            live = matching
        return PolicyDecision(requires_approval=any(grant.requires_approval for grant in live))

    def grants_for(self, agent: str, tool: Tool) -> list[ToolGrant]:
        """The grants of ``agent`` that cover ``tool`` and have not expired."""
        definition = self.definition(agent)
        if definition is None:
            return []
        now = self._clock()
        return [g for g in definition.grants if g.covers(tool.name) and not g.expired(now)]

    def allows_data(self, agent: str, scope: DataScope) -> bool:
        """Whether the platform may hand ``agent`` that kind of data."""
        if self.definitions is None:
            return True
        definition = self.definitions.get(agent)
        return definition is not None and scope in definition.data_scope

    # -- suspension --------------------------------------------------------------

    def suspensions(self, agent: str, tenant_id: str | None) -> list[Suspension]:
        """What stops ``agent`` for ``tenant_id``: the operator's suspension of
        it for every tenant, the tenant's own, or both."""
        scopes = [ALL_TENANTS] if tenant_id is None else [ALL_TENANTS, tenant_id]
        return [s for s in self.store.suspensions(scopes) if s.agent == agent]

    def suspend(self, agent: str, *, scope: str, reason: str, actor: str) -> Suspension:
        """Stop ``agent`` for the tenant ``scope``, or for :data:`ALL_TENANTS`.

        Raises :class:`AlreadySuspendedError` when it is suspended there.
        """
        reason = redact(" ".join(reason.split()))[:MAX_REASON_CHARS]
        if not reason:
            raise ValueError("a suspension needs a reason")
        suspension = Suspension(
            agent=agent,
            scope=_scope(scope),
            reason=reason,
            suspended_by=actor,
            suspended_at=self._clock(),
        )
        if not self.store.suspend(suspension):
            raise AlreadySuspendedError(f"agent {agent!r} is already suspended")
        logger.warning("agent suspended agent=%s scope=%s by=%s", agent, scope, actor)
        self._audit(
            "agent.suspended", actor=actor, agent=agent, scope=scope, details={"reason": reason}
        )
        return suspension

    def reinstate(self, agent: str, *, scope: str, actor: str) -> None:
        """Lift the suspension of ``agent`` in ``scope`` only.

        Raises :class:`NotSuspendedError` when there is none.
        """
        if not self.store.reinstate(agent, _scope(scope)):
            raise NotSuspendedError(f"agent {agent!r} is not suspended")
        logger.warning("agent reinstated agent=%s scope=%s by=%s", agent, scope, actor)
        self._audit("agent.reinstated", actor=actor, agent=agent, scope=scope)

    # -- audit -------------------------------------------------------------------

    def record_denied(
        self,
        agent: str,
        decision: PolicyDecision,
        *,
        actor: str,
        tenant_id: str | None,
        run_id: str | None = None,
        task_id: str | None = None,
    ) -> None:
        """Audit that ``agent`` was kept from working (``agent.denied``)."""
        logger.warning(
            "agent refused agent=%s code=%s run_id=%s task=%s",
            agent,
            decision.code,
            run_id,
            task_id,
        )
        self._audit(
            "agent.denied",
            actor=actor,
            agent=agent,
            scope=tenant_id,
            outcome=AuditOutcome.DENIED,
            details={"code": decision.code, "run_id": run_id, "task_id": task_id},
        )

    def _audit(
        self,
        action: str,
        *,
        actor: str,
        agent: str,
        scope: str | None = None,
        outcome: AuditOutcome = AuditOutcome.SUCCESS,
        details: Mapping[str, object] | None = None,
    ) -> None:
        if self.audit is None:
            return
        everyone = scope == ALL_TENANTS
        self.audit.record(
            action,
            actor=actor,
            tenant_id=None if everyone else scope,
            outcome=outcome,
            target_type="agent",
            target_id=agent,
            details={**(details or {}), **({"all_tenants": True} if everyone else {})},
        )


def _scope(scope: str) -> str:
    return scope if scope == ALL_TENANTS else validate_tenant_id(scope)
