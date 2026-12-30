import type { Metadata } from "next";
import { ProjectsView } from "@/components/app/ProjectsView";

export const metadata: Metadata = { title: "Projects", robots: { index: false } };

export default function ProjectsPage() {
  return <ProjectsView />;
}
