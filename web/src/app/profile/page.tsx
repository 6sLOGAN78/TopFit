"use client";

import Link from "next/link";
import { CircleAlert } from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { MemoryList, memoryNotes } from "@/components/profile/memories";
import { PreferenceForm } from "@/components/profile/preferences";
import { PrivacyControls } from "@/components/search/settings-sheet";
import { Button } from "@/components/ui/button";
import { getProfileApiProfileGet, listMemoriesApiMemoryGet } from "@/lib/api";
import { guestSession } from "@/lib/session";

// Chat in another tab can add a memory, so returning to this tab reads again.
const PRIVATE = {
  gcTime: 0,
  retry: false,
  refetchOnWindowFocus: "always",
} as const;

export default function Profile() {
  const client = useQueryClient();
  const session = useQuery({
    queryKey: ["private", "session"],
    queryFn: guestSession,
    gcTime: 0,
    retry: false,
  });
  const owner = session.data?.user.id;
  const profileKey = ["private", "profile", owner];
  const profile = useQuery({
    ...PRIVATE,
    queryKey: profileKey,
    enabled: !!owner,
    queryFn: async ({ signal }) =>
      (await getProfileApiProfileGet({ signal, throwOnError: true })).data,
  });
  const memories = useQuery({
    ...PRIVATE,
    queryKey: ["private", "memory", owner],
    enabled: !!owner,
    queryFn: async ({ signal }) =>
      (await listMemoriesApiMemoryGet({ signal, throwOnError: true })).data,
  });

  const sessionFailed = session.isError || session.data === null;
  const loading = !sessionFailed && (profile.isPending || memories.isPending);
  const failed =
    sessionFailed ||
    (!profile.data && profile.isError) ||
    (!memories.data && memories.isError);
  const preferences = profile.data?.preferences ?? {};
  const notes = memoryNotes(memories.data ?? [], preferences);

  function reload() {
    if (sessionFailed) return void session.refetch();
    void profile.refetch();
    void memories.refetch();
  }

  return (
    <div className="mx-auto w-full max-w-[688px] space-y-8 px-4 py-8 md:px-6">
      <h1 className="text-3xl leading-tight font-semibold text-balance sm:text-4xl">
        Profile
      </h1>
      {session.data?.user.is_guest ? (
        <p className="text-sm">
          You’re using TopFit as a guest, so this is kept only for this browser.{" "}
          <Link
            href="/account"
            className="font-semibold text-primary underline underline-offset-4"
          >
            Create an account or log in
          </Link>
        </p>
      ) : null}
      {loading ? (
        <>
          <p role="status">Loading your profile</p>
          <div
            aria-hidden="true"
            className="h-48 rounded-xl bg-surface motion-safe:animate-pulse"
          />
        </>
      ) : null}
      {failed && !loading ? (
        <div className="space-y-2">
          <p role="alert" className="flex gap-2 text-sm text-destructive">
            <CircleAlert aria-hidden="true" className="size-4 shrink-0" />
            Couldn’t load your profile.
          </p>
          <Button variant="outline" className="h-11 px-4" onClick={reload}>
            Retry
          </Button>
        </div>
      ) : null}
      {!sessionFailed && profile.data ? (
        <section className="space-y-3" aria-labelledby="preferences-heading">
          <h2 id="preferences-heading" className="font-semibold">
            Preferences
          </h2>
          {!profile.data.profile ? (
            <Link
              href="/onboarding"
              className="flex min-h-11 items-center text-sm font-semibold text-primary underline underline-offset-4"
            >
              Add a resume or profile details
            </Link>
          ) : null}
          {Object.keys(notes).length ? (
            <p className="text-sm text-muted-foreground">
              Values marked “From your memories” came from your chats. If you
              remove one here and save, that memory stops applying it.
            </p>
          ) : null}
          <PreferenceForm
            key={owner}
            preferences={preferences}
            notes={notes}
            queryKey={profileKey}
            onSaved={() => {
              for (const name of ["memory", "jobs"])
                void client.invalidateQueries({
                  queryKey: ["private", name, owner],
                });
            }}
          />
        </section>
      ) : null}
      {owner && memories.data ? (
        <MemoryList
          key={owner}
          owner={owner}
          memories={memories.data}
          preferences={preferences}
        />
      ) : null}
      <PrivacyControls heading="h2" />
    </div>
  );
}
