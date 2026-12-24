import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { PrototypeDashboard } from "./prototype";

export const metadata: Metadata = { title: "Prototype dashboard" };

/**
 * The dashboard of the first prototype, kept for reference. Its numbers are
 * simulated, so it opens in development only and nothing links to it: a
 * production build answers 404.
 */
export default function DashboardPage() {
  if (process.env.NODE_ENV === "production") notFound();
  return <PrototypeDashboard />;
}
