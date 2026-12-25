import type { Metadata } from "next";
import { Agent } from "@/features/agents/agent";
import { agentLabel } from "@/lib/format";

type Props = { params: Promise<{ name: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: agentLabel(decodeURIComponent((await params).name)) };
}

export default async function AgentPage({ params }: Props) {
  const name = decodeURIComponent((await params).name);
  return <Agent key={name} name={name} />;
}
