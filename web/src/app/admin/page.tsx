import type { Metadata } from "next";
import { AdminDashboard } from "@/components/admin/admin-dashboard";

// The title gives nothing away: everyone but an admin sees the not-found page here.
export const metadata: Metadata = {
  title: "TopFit",
  robots: { index: false, follow: false },
};

export default function Page() {
  return <AdminDashboard />;
}
