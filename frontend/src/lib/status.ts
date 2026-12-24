import { humanize } from "./format";

/**
 * Statuses in words. The tone gives the colour and the icon the shape, so a
 * status can be told without seeing colours. One that is not listed is shown
 * by its own name, in neutral.
 */
export type Tone = "good" | "bad" | "wait" | "live" | "quiet";
export type StatusIcon = "check" | "cross" | "pause" | "pulse" | "dot" | "dash" | "clock" | "warning";
export type StatusInfo = { label: string; tone: Tone; icon: StatusIcon };

const info = (label: string, tone: Tone, icon: StatusIcon): StatusInfo => ({ label, tone, icon });

const RUN: Record<string, StatusInfo> = {
  planning: info("Planning", "live", "pulse"),
  running: info("Running", "live", "pulse"),
  reviewing: info("Reviewing", "live", "pulse"),
  waiting: info("Waiting for a decision", "wait", "pause"),
  completed: info("Completed", "good", "check"),
  failed: info("Failed", "bad", "cross"),
  cancelled: info("Cancelled", "quiet", "dash"),
};

const TASK: Record<string, StatusInfo> = {
  pending: info("Queued", "quiet", "clock"),
  running: info("Running", "live", "pulse"),
  waiting: info("Waiting for a decision", "wait", "pause"),
  succeeded: info("Done", "good", "check"),
  failed: info("Failed", "bad", "cross"),
  skipped: info("Skipped", "quiet", "dash"),
  issues: info("Raised issues", "wait", "warning"),
};

const TOOL: Record<string, StatusInfo> = {
  executed: info("Ran", "good", "check"),
  failed: info("Failed", "bad", "cross"),
  denied: info("Refused", "bad", "cross"),
  pending_approval: info("Held for approval", "wait", "pause"),
  unknown: info("Outcome unknown", "bad", "warning"),
};

const APPROVAL: Record<string, StatusInfo> = {
  pending: info("Waiting for a decision", "wait", "pause"),
  approved: info("Approved, running", "live", "pulse"),
  executed: info("Approved, ran", "good", "check"),
  failed: info("Approved, then failed", "bad", "warning"),
  rejected: info("Denied", "bad", "cross"),
  expired: info("Expired", "quiet", "clock"),
  revoked: info("Revoked", "bad", "cross"),
  unknown: info("Needs checking", "bad", "warning"),
};

const DOCUMENT: Record<string, StatusInfo> = {
  processing: info("Processing", "live", "pulse"),
  ready: info("Ready", "good", "check"),
  failed: info("Failed", "bad", "cross"),
};

const AGENT: Record<string, StatusInfo> = {
  idle: info("Idle", "quiet", "dot"),
  queued: info("Queued", "quiet", "clock"),
  working: info("Working", "live", "pulse"),
  held: info("Waiting for a decision", "wait", "pause"),
  done: info("Done", "good", "check"),
  failed: info("Failed", "bad", "cross"),
};

const REGISTRY: Record<string, StatusInfo> = {
  active: info("Active", "good", "check"),
  agent_suspended: info("Suspended", "bad", "pause"),
  agent_expired: info("Registration expired", "bad", "clock"),
  agent_not_registered: info("Not registered", "bad", "warning"),
  agent_environment: info("Not for this environment", "bad", "dash"),
  policy_unavailable: info("Policy unavailable", "bad", "warning"),
};

const OUTCOME: Record<string, StatusInfo> = {
  success: info("Done", "good", "check"),
  denied: info("Denied", "bad", "cross"),
  failure: info("Failed", "wait", "warning"),
};

const CHECK: Record<string, StatusInfo> = {
  ok: info("Working", "good", "check"),
  error: info("Not working", "bad", "cross"),
  ready: info("Ready", "good", "check"),
  degraded: info("Degraded", "wait", "warning"),
  checking: info("Checking", "quiet", "clock"),
  starting: info("Starting", "live", "pulse"),
  draining: info("Shutting down", "wait", "pause"),
  not_ready: info("Not ready", "bad", "cross"),
};

const KINDS = {
  run: RUN,
  task: TASK,
  tool: TOOL,
  approval: APPROVAL,
  document: DOCUMENT,
  agent: AGENT,
  registry: REGISTRY,
  outcome: OUTCOME,
  check: CHECK,
};

export type StatusKind = keyof typeof KINDS;

export const statusInfo = (kind: StatusKind, status: string): StatusInfo =>
  KINDS[kind][status] ?? info(humanize(status), "quiet", "dot");
