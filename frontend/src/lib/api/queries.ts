"use client";

import {
  keepPreviousData,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { isTerminal, isWaiting } from "@/lib/execution";
import { api, ApiError, type NewRun } from "./client";
import type { Approval, Operation, Run } from "./schemas";

/**
 * Server state. The backend has no event stream, so what changes is polled:
 * quickly while a run is in progress (a run in progress is served from
 * memory), slowly otherwise, and not at all in a hidden tab, which is what
 * TanStack Query does by default. A run that waits for a person can do so for
 * hours, so it is asked about less often. A finished run never changes, so it
 * is fetched once.
 */
export const POLL = {
  activeRun: 1_000,
  waitingRun: 3_000,
  runsWhileActive: 2_500,
  runsIdle: 10_000,
  approvals: 4_000,
  documentsProcessing: 2_000,
  health: 15_000,
  workspace: 30_000,
};

export const keys = {
  workspace: ["workspace"] as const,
  health: ["health"] as const,
  ready: ["ready"] as const,
  runs: ["runs"] as const,
  run: (id: string) => ["run", id] as const,
  trace: (id: string) => ["trace", id] as const,
  approvals: ["approvals"] as const,
  operations: ["operations"] as const,
  tools: ["tools"] as const,
  audit: ["audit"] as const,
  usage: ["usage"] as const,
  registry: ["registry"] as const,
  conversations: ["conversations"] as const,
  documents: ["documents"] as const,
  attachments: ["attachments"] as const,
  vision: ["vision"] as const,
};

/** Refused or not found is an answer: only failures to answer are tried again. */
export function shouldRetry(failures: number, error: unknown): boolean {
  if (error instanceof ApiError && error.status > 0 && !error.unavailable) return false;
  return failures < 2;
}

export const useWorkspace = () =>
  useQuery({
    queryKey: keys.workspace,
    queryFn: ({ signal }) => api.workspace(signal),
    refetchInterval: POLL.workspace,
    staleTime: 10_000,
  });

/** Whether the role allows something, as the backend reports it. False until it has. */
export function useCan(permission: string): boolean {
  return useWorkspace().data?.principal.permissions.includes(permission) ?? false;
}

/** The caller, as runs, approvals and audit events name it. */
export const useSelf = () => useWorkspace().data?.principal.id ?? null;

export const useReadiness = () =>
  useQuery({
    queryKey: keys.ready,
    queryFn: ({ signal }) => api.ready(signal),
    refetchInterval: POLL.health,
  });

/** Whether the backend process answers, and how fast. */
export const useHealth = () =>
  useQuery({ queryKey: keys.health, queryFn: ({ signal }) => api.health(signal), refetchInterval: POLL.health });

export const RUNS_LIMIT = 100;

export const useRuns = () =>
  useQuery({
    queryKey: keys.runs,
    queryFn: ({ signal }) => api.runs(RUNS_LIMIT, signal),
    refetchInterval: ({ state }) =>
      state.data?.some((run) => !isTerminal(run.status) && run.status !== "waiting") ? POLL.runsWhileActive : POLL.runsIdle,
  });

/** How long until a run in this state is worth another look. */
const nextLook = (status: string | undefined) =>
  status === undefined ? POLL.activeRun : isTerminal(status) ? (false as const) : status === "waiting" ? POLL.waitingRun : POLL.activeRun;

const runOptions = (id: string) => ({
  queryKey: keys.run(id),
  queryFn: ({ signal }: { signal: AbortSignal }) => api.run(id, signal),
  staleTime: (query: { state: { data?: Run } }) =>
    query.state.data && isTerminal(query.state.data.status) ? Infinity : 0,
  refetchInterval: (query: { state: { data?: Run } }) => nextLook(query.state.data?.status),
});

export const useRun = (id: string | null) => useQuery({ ...runOptions(id ?? ""), enabled: id !== null });

/** Details of several runs, for the agents' history. */
export const useRunDetails = (ids: string[]) =>
  useQueries({
    queries: ids.map((id) => runOptions(id)),
    combine: (results) => ({
      runs: results.flatMap((r) => (r.data ? [r.data] : [])),
      isPending: results.some((r) => r.isPending),
    }),
  });

/** The steps of a run. `active` keeps them coming; one last fetch follows its end. */
export const useTrace = (run: Pick<Run, "id" | "status"> | undefined) => {
  const over = run ? isTerminal(run.status) : false;
  return useQuery({
    queryKey: [...keys.trace(run?.id ?? ""), over],
    queryFn: ({ signal }) => api.trace(run!.id, signal),
    enabled: run !== undefined,
    staleTime: over ? Infinity : 0,
    refetchInterval: nextLook(run?.status),
    placeholderData: (previous) => (previous?.run_id === run?.id ? previous : undefined),
  });
};

export function useApprovals() {
  const enabled = useWorkspace().data?.features.tools ?? false;
  return useQuery({
    queryKey: keys.approvals,
    queryFn: ({ signal }) => api.approvals({ limit: 200 }, signal),
    refetchInterval: POLL.approvals,
    enabled,
  });
}

/** The approvals waiting for a decision that have not run out of time. */
export function usePendingApprovals(): Approval[] {
  return useApprovals().data?.filter((a) => isWaiting(a)) ?? [];
}

/** The actions nobody knows the outcome of, of one run or of all. Each one needs a person to look. */
export function useDoubts(run?: string): Operation[] {
  const enabled = useWorkspace().data?.features.tools ?? false;
  const { data } = useQuery({
    queryKey: keys.operations,
    queryFn: ({ signal }) => api.operations({ status: "needs_review", limit: 200 }, signal),
    refetchInterval: POLL.approvals,
    enabled,
  });
  return run === undefined ? (data ?? NO_DOUBTS) : (data ?? NO_DOUBTS).filter((doubt) => doubt.run_id === run);
}
const NO_DOUBTS: Operation[] = [];

export function useTools() {
  const enabled = useWorkspace().data?.features.tools ?? false;
  return useQuery({ queryKey: keys.tools, queryFn: ({ signal }) => api.tools(signal), enabled, staleTime: 60_000 });
}

export const useAudit = (params: { action?: string; since?: string; limit: number }, enabled: boolean) =>
  useQuery({
    queryKey: [...keys.audit, params],
    queryFn: ({ signal }) => api.audit(params, signal),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: POLL.health,
  });

export const useUsage = (params: { since?: string; group_by: "model" | "day" | "run" }, enabled: boolean) =>
  useQuery({
    queryKey: [...keys.usage, params],
    queryFn: ({ signal }) => api.usage(params, signal),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });

/** The agents as their rules see them: registration, tools and suspensions. */
export function useRegistry() {
  const enabled = useCan("agents:read");
  return useQuery({ queryKey: keys.registry, queryFn: ({ signal }) => api.registry(signal), enabled, staleTime: 15_000 });
}

export function useConversations() {
  const enabled = useWorkspace().data?.features.memory ?? false;
  return useQuery({ queryKey: keys.conversations, queryFn: ({ signal }) => api.conversations(signal), enabled });
}

export const useConversation = (id: string | null) =>
  useQuery({
    queryKey: [...keys.conversations, id],
    queryFn: ({ signal }) => api.conversation(id!, signal),
    enabled: id !== null,
  });

export function useDocuments() {
  const enabled = useWorkspace().data?.features.knowledge ?? false;
  return useQuery({
    queryKey: keys.documents,
    queryFn: ({ signal }) => api.documents(signal),
    enabled,
    refetchInterval: ({ state }) =>
      state.data?.some((d) => d.status === "processing") ? POLL.documentsProcessing : false,
  });
}

export function useAttachments() {
  const enabled = useWorkspace().data?.features.attachments ?? false;
  return useQuery({ queryKey: keys.attachments, queryFn: ({ signal }) => api.attachments(signal), enabled });
}

export const useVisionNotice = (enabled: boolean) =>
  useQuery({ queryKey: keys.vision, queryFn: ({ signal }) => api.visionNotice(signal), enabled });

// Changes. The server's answer is what is shown: nothing is assumed to have worked.

function storeRun(client: QueryClient, run: Run) {
  client.setQueryData(keys.run(run.id), run);
  void client.invalidateQueries({ queryKey: keys.runs });
}

export function useStartRun() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ body, key }: { body: NewRun; key: string }) => api.startRun(body, key),
    onSuccess: (run) => storeRun(client, run),
    onError: () => client.invalidateQueries({ queryKey: keys.runs }),
  });
}

export function useCancelRun() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.cancelRun(id),
    onSuccess: (run) => storeRun(client, run),
    onError: (_error, id) => client.invalidateQueries({ queryKey: keys.run(id) }),
  });
}

export function useResumeRun() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.resumeRun(id),
    onSuccess: (run, id) => {
      storeRun(client, run);
      // The one that was resumed says so now, and cannot be resumed again.
      void client.invalidateQueries({ queryKey: keys.run(id) });
    },
    onError: (_error, id) =>
      Promise.all([client.invalidateQueries({ queryKey: keys.runs }), client.invalidateQueries({ queryKey: keys.run(id) })]),
  });
}

/** What changes when somebody decides or checks something: the run goes on by itself. */
const afterPerson = (client: QueryClient, run: string | null | undefined) =>
  Promise.all([
    client.invalidateQueries({ queryKey: keys.approvals }),
    client.invalidateQueries({ queryKey: keys.operations }),
    client.invalidateQueries({ queryKey: keys.audit }),
    client.invalidateQueries({ queryKey: keys.runs }),
    run ? client.invalidateQueries({ queryKey: keys.run(run) }) : null,
  ]);

/**
 * Approves or rejects. Not retried and not optimistic: the backend decides
 * each request once, and a second decision gets a 409, after which the list is
 * read again to show the one that stands.
 */
export function useDecideApproval() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, approve, reason }: { id: string; approve: boolean; reason?: string }) =>
      approve ? api.approve(id) : api.reject(id, reason),
    onSuccess: (decided) => {
      client.setQueryData<Approval[]>(keys.approvals, (all) =>
        all?.map((approval) => (approval.id === decided.id ? decided : approval)),
      );
    },
    onSettled: (decided) => afterPerson(client, decided?.run_id),
  });
}

/** Records what a person found out about an action in doubt. Nothing is sent to the tool. */
export function useResolveOperation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, outcome, note }: { id: string; outcome: "done" | "not_done"; note?: string }) =>
      api.resolveOperation(id, outcome, note),
    onSettled: (resolved) => afterPerson(client, resolved?.run_id),
  });
}

export function useAgentSuspension() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ name, reason }: { name: string; reason: string | null }) =>
      reason === null ? api.reinstateAgent(name) : api.suspendAgent(name, reason),
    onSettled: () => client.invalidateQueries({ queryKey: keys.registry }),
  });
}

/** Deletes one thing of a list and reads the list again. */
function useDelete(remove: (id: string) => Promise<void>, key: readonly string[]) {
  const client = useQueryClient();
  return useMutation({ mutationFn: remove, onSettled: () => client.invalidateQueries({ queryKey: key }) });
}
export const useDeleteConversation = () => useDelete(api.deleteConversation, keys.conversations);
export const useDeleteDocument = () => useDelete(api.deleteDocument, keys.documents);
export const useDeleteAttachment = () => useDelete(api.deleteAttachment, keys.attachments);
