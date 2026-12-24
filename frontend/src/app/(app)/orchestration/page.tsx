import type { Metadata } from "next";
import { Orchestration } from "@/features/orchestration/orchestration";

export const metadata: Metadata = { title: "Orchestration" };

export default function OrchestrationPage() {
  return <Orchestration />;
}
