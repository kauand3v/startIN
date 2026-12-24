import type { Metadata } from "next";
import { Agents } from "@/features/agents/agents";

export const metadata: Metadata = { title: "Agents" };

export default function AgentsPage() {
  return <Agents />;
}
