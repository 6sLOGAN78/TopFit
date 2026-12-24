import type { Metadata } from "next";
import { EvalsPage } from "@/components/evals/evals-page";
import published from "@/content/eval-runs.json";

export const metadata: Metadata = {
  title: "Test results · TopFit",
  description: "How well TopFit ranks jobs, chats and reads resumes.",
};

export default function Page() {
  return <EvalsPage runs={published.runs} />;
}
