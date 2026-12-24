import type { Metadata } from "next";
import { Workspace } from "@/features/workspace/workspace";

export const metadata: Metadata = { title: "Workspace" };

export default function WorkspacePage() {
  return <Workspace />;
}
