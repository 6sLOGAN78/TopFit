"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { CircleAlert } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import {
  ProfileEditor,
  readProfile,
} from "@/components/profile/profile-editor";
import {
  PreferenceEditor,
  edits,
  readValues,
  toValues,
} from "@/components/profile/preferences";
import { guestSession } from "@/lib/session";
import {
  getProfileApiProfileGet,
  uploadResumeApiProfileResumePost,
  updateProfileApiProfilePut,
} from "@/lib/api";
import type { CandidateProfile, ProfileView } from "@/lib/api/types.gen";

const headings = [
  "Choose a resume",
  "Review your profile",
  "Choose your preferences",
];
const uploadProblems: Record<string, string> = {
  scanned: "This looks like a scan.",
  invalid: "We couldn’t read this format.",
  timeout: "Reading your file timed out.",
  encrypted: "This file is password-protected.",
  too_large: "The file is too large.",
  too_many_pages: "The resume exceeds the page or text limit.",
};
export default function Onboarding() {
  const [draft, setDraft] = useState<ProfileView>();
  const [profile, setProfile] = useState<CandidateProfile>();
  const [step, setStep] = useState(1);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const file = useRef<HTMLInputElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const router = useRouter();
  const client = useQueryClient();
  // Announce a new step, but leave focus alone when the page first loads.
  const shownStep = useRef(step);
  useEffect(() => {
    if (shownStep.current === step) return;
    shownStep.current = step;
    heading.current?.focus();
  }, [step]);

  async function start(upload?: File) {
    setError("");
    if (upload && upload.size > 5000000) {
      setError("Choose a file no larger than 5 MB.");
      return;
    }
    if (draft && !upload) {
      setStep(2);
      return;
    }
    setBusy(upload ? "Reading resume…" : "Loading profile…");
    try {
      await guestSession();
      const { data: current } = await getProfileApiProfileGet({
        throwOnError: true,
      });
      if (upload) {
        const { data, error } = await uploadResumeApiProfileResumePost({
          body: { file: upload },
        });
        if (!data) {
          setError(
            [uploadProblems[error?.error?.code ?? ""], error?.error?.message]
              .filter(Boolean)
              .join(" ") ||
              "Couldn’t read your resume. Try again or enter your details manually.",
          );
          return;
        }
        setDraft({ ...current, ...data });
      } else setDraft(current);
      setVersion((v) => v + 1);
      setStep(2);
    } catch {
      setError(
        "Couldn’t load your details. Check your connection and try again.",
      );
    } finally {
      setBusy("");
    }
  }

  async function save(form: HTMLFormElement) {
    if (!profile || !draft) return;
    const mine = readValues(form); // before saving disables the fields
    setError("");
    setBusy("Saving profile…");
    try {
      // Preferences include what chat remembered, so send only what was edited here.
      const { data: latest } = await getProfileApiProfileGet({
        throwOnError: true,
      });
      const preferences = edits(
        toValues(draft.preferences ?? {}),
        mine,
        toValues(latest.preferences ?? {}),
      );
      await updateProfileApiProfilePut({
        body: { profile, ...(preferences && { preferences }) },
        throwOnError: true,
      });
      await client.invalidateQueries();
      router.replace("/feed");
    } catch {
      setError("Couldn’t save your profile. Check your details and try again.");
      setBusy("");
    }
  }

  return (
    <div className="mx-auto w-full max-w-[688px] space-y-8 px-4 py-8 md:px-6">
      <header className="space-y-2">
        <p className="text-sm text-muted-foreground">Step {step} of 3</p>
        <h1
          ref={heading}
          tabIndex={-1}
          className="text-3xl leading-tight font-semibold text-balance sm:text-4xl"
        >
          {headings[step - 1]}
        </h1>
        <div className="flex gap-2" aria-hidden>
          {headings.map((h, i) => (
            <div
              key={h}
              className={
                "h-1 flex-1 rounded-full " +
                (i < step ? "bg-primary" : "bg-border")
              }
            />
          ))}
        </div>
      </header>
      {step === 1 && (
        <section className="space-y-4 rounded-xl border p-4 text-sm">
          <p>
            We send your extracted resume text to an external AI provider to
            draft your profile. We discard the file and keep the text until you
            replace or delete it. You can enter your details manually instead.
          </p>
          <label className="grid gap-3 font-semibold">
            PDF, DOCX or TXT, up to 5 MB and 10 pages
            <input
              ref={file}
              className="w-full min-w-0 cursor-pointer rounded-lg border border-input pr-2 font-normal file:mr-2 file:min-h-11 file:cursor-pointer file:bg-primary file:px-3 file:font-semibold file:text-primary-foreground"
              type="file"
              accept=".pdf,.docx,.txt"
              disabled={!!busy}
              onChange={(e) => {
                const upload = e.target.files?.[0];
                e.target.value = "";
                if (upload) void start(upload);
              }}
            />
          </label>
          {error && (
            <Button
              variant="outline"
              className="h-11"
              onClick={() => file.current?.click()}
            >
              Choose another file
            </Button>
          )}
          <Button
            variant="outline"
            disabled={!!busy}
            className="h-11 w-full"
            onClick={() => start()}
          >
            {draft ? "Return to your draft" : "Continue without a resume"}
          </Button>
          <p>
            Or{" "}
            <Link
              href="/chat"
              className="font-semibold text-primary underline underline-offset-4"
            >
              build it in chat
            </Link>
            : ask “build my profile” and answer a few questions.
          </p>
        </section>
      )}
      {draft && (
        <form
          key={version}
          hidden={step !== 2}
          onInvalid={(e) => {
            if (
              e.target ===
              e.currentTarget.querySelector(
                "input:invalid, select:invalid, textarea:invalid",
              )
            )
              (e.target as HTMLElement).focus();
          }}
          onSubmit={(e) => {
            e.preventDefault();
            setProfile(readProfile(e.currentTarget));
            setStep(3);
          }}
        >
          <div className="space-y-6">
            <ProfileEditor
              profile={draft.profile}
              unmapped={draft.skills_unmapped ?? []}
            />
            <div className="flex flex-wrap justify-between gap-2">
              <Button
                type="button"
                variant="outline"
                className="h-11"
                onClick={() => setStep(1)}
              >
                Back
              </Button>
              <Button type="submit" className="h-11">
                Set preferences
              </Button>
            </div>
          </div>
        </form>
      )}
      {draft && (
        <form
          hidden={step !== 3}
          onInvalid={(e) => {
            if (
              e.target ===
              e.currentTarget.querySelector(
                "input:invalid, select:invalid, textarea:invalid",
              )
            )
              (e.target as HTMLElement).focus();
          }}
          onSubmit={(e) => {
            e.preventDefault();
            void save(e.currentTarget);
          }}
        >
          <fieldset className="min-w-0 space-y-6" disabled={!!busy}>
            <PreferenceEditor preferences={draft.preferences ?? {}} />
            <div className="flex flex-wrap justify-between gap-2">
              <Button
                type="button"
                variant="outline"
                className="h-11"
                onClick={() => {
                  setError("");
                  setStep(2);
                }}
              >
                Back
              </Button>
              <Button type="submit" className="h-11">
                Save and view jobs
              </Button>
            </div>
          </fieldset>
        </form>
      )}
      {busy && <p role="status">{busy}</p>}
      {error && (
        <p role="alert" className="flex gap-2 text-sm text-destructive">
          <CircleAlert aria-hidden="true" className="size-4 shrink-0" />
          {error}
        </p>
      )}
    </div>
  );
}
