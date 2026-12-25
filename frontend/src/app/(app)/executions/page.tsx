import type { Metadata } from "next";
import { Executions } from "@/features/executions/executions";

export const metadata: Metadata = { title: "Executions" };

export default function ExecutionsPage() {
  return <Executions />;
}
