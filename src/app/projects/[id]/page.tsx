import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ProjectView } from "@/components/app/ProjectView";

export const metadata: Metadata = { title: "Project", robots: { index: false } };

export default async function ProjectPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[A-Za-z0-9]{1,32}$/.test(id)) notFound();
  return <ProjectView id={id} />;
}
