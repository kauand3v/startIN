/** Text for numbers and times. All times are shown in the browser's time zone. */

const LOCALE = "en-US";

export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return "–";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ${Math.floor(seconds % 60)} s`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours} h ${minutes % 60} min`;
  return `${Math.floor(hours / 24)} days`;
}

const time = new Intl.DateTimeFormat(LOCALE, { hour: "numeric", minute: "2-digit" });
const timeSeconds = new Intl.DateTimeFormat(LOCALE, { hour: "numeric", minute: "2-digit", second: "2-digit" });
const dateTime = new Intl.DateTimeFormat(LOCALE, {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const full = new Intl.DateTimeFormat(LOCALE, { dateStyle: "medium", timeStyle: "long" });

const valid = (value: string | null | undefined) => {
  const date = value ? new Date(value) : null;
  return date && !Number.isNaN(date.getTime()) ? date : null;
};

export const formatTime = (value: string | null | undefined) => {
  const date = valid(value);
  return date ? time.format(date) : "–";
};
export const formatTimeSeconds = (value: string | null | undefined) => {
  const date = valid(value);
  return date ? timeSeconds.format(date) : "–";
};
export const formatDateTime = (value: string | null | undefined) => {
  const date = valid(value);
  return date ? dateTime.format(date) : "–";
};
export const formatFull = (value: string | null | undefined) => {
  const date = valid(value);
  return date ? full.format(date) : "–";
};

/** "in 12 min", "3 h ago". */
export function formatRelative(value: string | null | undefined, now: number = Date.now()): string {
  const date = valid(value);
  if (!date) return "–";
  const diff = date.getTime() - now;
  const abs = Math.abs(diff);
  const say = (text: string) => (diff > 0 ? `in ${text}` : `${text} ago`);
  if (abs < 45_000) return diff > 0 ? "in moments" : "just now";
  const minutes = Math.round(abs / 60_000);
  if (minutes < 60) return say(`${minutes} min`);
  const hours = Math.round(minutes / 60);
  if (hours < 36) return say(`${hours} h`);
  return say(`${Math.round(hours / 24)} days`);
}

/** For something that has happened: never in the future, whatever the two clocks say. */
export function formatAgo(value: string | null | undefined, now: number = Date.now()): string {
  const date = valid(value);
  return date ? formatRelative(value, Math.max(now, date.getTime())) : "–";
}

export const formatNumber = (value: number) => new Intl.NumberFormat(LOCALE).format(value);

export const formatCompact = (value: number) =>
  new Intl.NumberFormat(LOCALE, { notation: "compact", maximumFractionDigits: 1 }).format(value);

export function formatCost(amount: number | null | undefined, currency = "USD"): string {
  if (amount === null || amount === undefined) return "Not priced";
  try {
    return new Intl.NumberFormat(LOCALE, {
      style: "currency",
      currency,
      minimumFractionDigits: 2,
      maximumFractionDigits: amount !== 0 && Math.abs(amount) < 0.1 ? 5 : 2,
    }).format(amount);
  } catch {
    return `${amount} ${currency}`;
  }
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${Math.round(kb)} KB`;
  return `${(kb / 1024).toFixed(1)} MB`;
}

/** Any value as readable text, for arguments and results. */
export function formatJson(value: unknown): string {
  return typeof value === "string" ? value : (JSON.stringify(value, null, 2) ?? "");
}

/** Identifiers are long: the start is enough to tell them apart. */
export const shortId = (id: string) => (/^[0-9a-f-]{13,}$/i.test(id) ? id.slice(0, 8) : id);

/** The first letter in upper case. */
export const sentence = (text: string) => (text ? text[0]!.toUpperCase() + text.slice(1) : text);

/** "sensitive_read" as "Sensitive read". */
export function humanize(value: string): string {
  const words = value.replace(/[_.-]+/g, " ").trim();
  return sentence(words) || value;
}

export const agentLabel = humanize;

/** Who the backend says did something, for the middle of a sentence: "key:4f2a…", "agent:analyst", "slack:U1", "system". */
export function actorLabel(actor: string | null | undefined, self?: string | null): string {
  if (!actor) return "Not recorded";
  if (actor === self) return "you";
  const [kind, id = ""] = [actor.split(":", 1)[0]!, actor.slice(actor.indexOf(":") + 1)];
  if (actor.includes(":")) {
    if (kind === "key") return `Key ${shortId(id)}`;
    if (kind === "agent") return agentLabel(id);
    if (kind === "slack") return `Slack user ${id}`;
  }
  if (actor === "system") return "startIN";
  if (actor === "cli") return "The operator";
  if (actor === "shared-key") return "The shared key";
  if (actor === "anonymous") return "Not signed in";
  return actor;
}

/** "openai/gpt-5" as "gpt-5". */
export const modelName = (ref: string) => ref.slice(ref.indexOf("/") + 1);

export const plural = (n: number, word: string, many = `${word}s`) =>
  `${formatNumber(n)} ${n === 1 ? word : many}`;

/** The words of a Markdown text without its marks, for an excerpt. */
export const plainText = (markdown: string) =>
  markdown
    .replace(/^\s*(#{1,6}|[-*+>]|\d+\.)\s+/gm, "")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[*_`~|]{1,3}/g, "")
    .replace(/\s+/g, " ")
    .trim();
