import type { Metadata } from "next";
import { JobPage } from "@/components/jobs/job-page";

// The text belongs to third parties, so search engines should index the original instead.
export const metadata: Metadata = {
  title: "Job details | TopFit",
  robots: { index: false, follow: false },
};

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export default async function Page({
  params,
  searchParams,
}: PageProps<"/jobs/[id]">) {
  const { id } = await params;
  const { from } = await searchParams;
  const jobId = /^[1-9]\d{0,14}$/.test(id) ? Number(id) : null;
  // A broken link still shows the job, without the ranking.
  const searchLogId = typeof from === "string" && UUID.test(from) ? from : null;
  return <JobPage id={jobId} searchLogId={searchLogId} />;
}
