import type { Metadata } from "next";
import { AccountPanel } from "@/components/account/account-panel";

export const metadata: Metadata = {
  title: "Account | TopFit",
  description: "Create an account to keep your saved jobs and preferences.",
};

export default function Account() {
  return (
    <div className="mx-auto w-full max-w-md space-y-6 px-4 py-8">
      <AccountPanel />
    </div>
  );
}
