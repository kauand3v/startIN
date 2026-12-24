import {
  Box,
  BookOpen,
  CirclePlay,
  Folder,
  LayoutGrid,
  Link2,
  ShieldCheck,
  SlidersHorizontal,
  Waypoints,
  Activity,
  type LucideIcon,
} from "lucide-react";

export type Destination = {
  href: string;
  label: string;
  icon: LucideIcon;
  /** Pressed after "g". */
  key: string;
  about: string;
};

export const DESTINATIONS: Destination[] = [
  { href: "/", label: "Overview", icon: LayoutGrid, key: "o", about: "The Command Center" },
  { href: "/workspace", label: "Workspace", icon: Folder, key: "w", about: "Conversations and images" },
  { href: "/executions", label: "Executions", icon: CirclePlay, key: "e", about: "Everything that was run" },
  { href: "/agents", label: "Agents", icon: Box, key: "a", about: "Who does the work" },
  { href: "/orchestration", label: "Orchestration", icon: Waypoints, key: "r", about: "Tasks and what they depend on" },
  { href: "/knowledge", label: "Knowledge", icon: BookOpen, key: "k", about: "Documents and memory" },
  { href: "/governance", label: "Governance", icon: ShieldCheck, key: "v", about: "Approvals, permissions, audit" },
  { href: "/integrations", label: "Integrations", icon: Link2, key: "i", about: "Models, tools and channels" },
  { href: "/system", label: "System", icon: Activity, key: "s", about: "Health, limits and usage" },
  { href: "/settings", label: "Settings", icon: SlidersHorizontal, key: "t", about: "Your preferences" },
];

export const isCurrent = (href: string, pathname: string) =>
  href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
