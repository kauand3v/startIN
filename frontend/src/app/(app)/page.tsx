import type { Metadata } from "next";
import { CommandCenter } from "@/features/command/command-center";

export const metadata: Metadata = { title: "Command Center" };

export default function OverviewPage() {
  return <CommandCenter />;
}
