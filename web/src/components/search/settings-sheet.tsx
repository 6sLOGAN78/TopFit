"use client";

import { useRef, useState } from "react";
import { useQueryClient, useQuery } from "@tanstack/react-query";
import { Settings2 } from "lucide-react";
import { metaApiMetaGetOptions } from "@/lib/api/@tanstack/react-query.gen";
import { setParseModel, useParseModel } from "@/lib/parse-model";
import type { ParseModel } from "@/lib/search-params";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetDescription,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";

import { useRouter } from "next/navigation";
import { clearGuestSession } from "@/lib/session";
import {
  deleteAccountApiAuthAccountDelete,
  deleteResumeApiProfileResumeDelete,
} from "@/lib/api";
import Link from "next/link";
import { useTheme } from "@/app/providers";
import type { Theme } from "@/lib/theme";
const MODELS: { value: ParseModel; name: string; description: string }[] = [
  {
    value: "haiku",
    name: "Claude Haiku",
    description:
      "Reads the parts of your search that rules can't place, such as unusual city names.",
  },
  {
    value: "jev",
    name: "Jev",
    description: "TypeSafe AI's decision model. Experimental.",
  },
];

export function SettingsSheet() {
  const [open, setOpen] = useState(false);
  const meta = useQuery(metaApiMetaGetOptions());
  const allowed: ParseModel[] = meta.data?.parse_models ?? ["haiku"];
  const parseModel = useParseModel(allowed);
  const [note, setNote] = useState("");
  const choices = MODELS.filter((m) => allowed.includes(m.value));

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger
        render={
          <Button
            type="button"
            variant="ghost"
            aria-label="Search settings"
            className="size-11"
          />
        }
      >
        <Settings2 aria-hidden="true" className="size-5" />
      </SheetTrigger>
      <SheetContent className="w-full overflow-y-auto pb-6 border-l border-hairline bg-background sm:max-w-sm">
        <SheetHeader>
          <SheetTitle className="text-base font-semibold">
            Search settings
          </SheetTitle>
        </SheetHeader>
        <ThemeChoice />
        <div className="flex flex-col gap-4 px-4">
          <Label id="parse-model-label" className="text-sm font-semibold">
            Query parsing model
          </Label>
          {choices.length > 1 ? (
            <RadioGroup
              aria-labelledby="parse-model-label"
              value={parseModel}
              onValueChange={(v) => {
                const next = v as ParseModel;
                setParseModel(next);
                setNote(
                  `Search re-run with ${MODELS.find((m) => m.value === next)?.name}`,
                );
              }}
            >
              {choices.map((m) => (
                <div key={m.value} className="flex items-start gap-3 py-2">
                  <RadioGroupItem
                    id={`parse-model-${m.value}`}
                    value={m.value}
                    className="mt-0.5"
                  />
                  <Label
                    htmlFor={`parse-model-${m.value}`}
                    className="flex flex-col items-start gap-1"
                  >
                    <span className="text-sm font-semibold">{m.name}</span>
                    <span className="text-sm leading-normal font-normal text-muted-foreground">
                      {m.description}
                    </span>
                  </Label>
                </div>
              ))}
            </RadioGroup>
          ) : (
            <p className="text-sm">Claude Haiku</p>
          )}
          <p className="text-xs leading-[1.4] text-muted-foreground">
            Rules always read your search first. The model only sees the words
            the rules couldn&apos;t place, and never your other details. Saved
            in this browser.
          </p>
          <p className="sr-only" aria-live="polite" role="status">
            {note}
          </p>
        </div>
        <div className="space-y-4 border-t p-4">
          <Link
            href="/onboarding"
            onClick={() => setOpen(false)}
            className="flex min-h-11 items-center font-semibold underline"
          >
            Edit profile and preferences
          </Link>
          <PrivacyControls onErase={() => setOpen(false)} />
        </div>
      </SheetContent>
    </Sheet>
  );
}

const THEMES: { value: Theme; name: string }[] = [
  { value: "system", name: "System" },
  { value: "light", name: "Light" },
  { value: "dark", name: "Dark" },
];

function ThemeChoice() {
  const { theme, setTheme } = useTheme();
  return (
    <div className="flex flex-col gap-2 px-4">
      <Label id="theme-label" className="text-sm font-semibold">
        Theme
      </Label>
      <RadioGroup
        aria-labelledby="theme-label"
        className="gap-0"
        value={theme}
        onValueChange={(v) => setTheme(v as Theme)}
      >
        {THEMES.map((t) => (
          <div key={t.value} className="flex min-h-11 items-center gap-3">
            <RadioGroupItem id={`theme-${t.value}`} value={t.value} />
            <Label
              htmlFor={`theme-${t.value}`}
              className="min-h-11 flex-1 text-sm font-normal"
            >
              {t.name}
            </Label>
          </div>
        ))}
      </RadioGroup>
    </div>
  );
}

export function PrivacyControls({
  onErase,
  heading: Heading = "h3",
}: {
  onErase?: () => void;
  heading?: "h2" | "h3";
}) {
  const [note, setNote] = useState("");
  return (
    <section className="grid gap-3">
      <Heading className="font-semibold">Your data</Heading>
      <Deletion
        account={false}
        done={() =>
          setNote(
            "Resume text deleted. Your profile and saved jobs are unchanged.",
          )
        }
      />
      <Deletion
        account
        done={() => {
          setNote("");
          onErase?.();
        }}
      />
      {note && <p role="status">{note}</p>}
    </section>
  );
}

function Deletion({ account, done }: { account: boolean; done: () => void }) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);
  const [confirmation, setConfirmation] = useState("");
  const cancel = useRef<HTMLButtonElement>(null);
  const client = useQueryClient();
  const router = useRouter();
  const title = account ? "Delete all my data" : "Delete resume text";
  async function remove() {
    setPending(true);
    setFailed(false);
    try {
      if (account) {
        await deleteAccountApiAuthAccountDelete({
          body: { confirm: "DELETE" },
          throwOnError: true,
        });
        clearGuestSession();
        // Stops chat streams and empties the chat before the caches go.
        window.dispatchEvent(new Event("rk:private-data-cleared"));
        client.clear();
        router.replace("/");
      } else await deleteResumeApiProfileResumeDelete({ throwOnError: true });
      setOpen(false);
      done();
    } catch {
      setFailed(true);
    } finally {
      setPending(false);
    }
  }
  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        if (!pending) {
          setConfirmation("");
          setFailed(false);
          setOpen(next);
        }
      }}
    >
      <SheetTrigger
        render={<Button variant="outline" className="h-11 text-destructive" />}
      >
        {title}
      </SheetTrigger>
      <SheetContent
        initialFocus={cancel}
        showCloseButton={false}
        className="w-full overflow-y-auto p-4"
      >
        <SheetTitle>{title}?</SheetTitle>
        <SheetDescription>
          {account
            ? "This removes your resume text, profile, preferences, searches, chats, memories and saved jobs. You cannot undo this. The privacy page says what stays."
            : "This removes the extracted text. Your profile, preferences and saved jobs will remain."}
        </SheetDescription>
        {account && (
          <label className="grid gap-2">
            Type DELETE to confirm
            <input
              autoComplete="off"
              className="h-11 w-full min-w-0 rounded-lg border border-input bg-background px-2 text-base"
              value={confirmation}
              onChange={(e) => setConfirmation(e.target.value)}
            />
          </label>
        )}
        <Button
          ref={cancel}
          variant="outline"
          className="h-11"
          disabled={pending}
          onClick={() => setOpen(false)}
        >
          Cancel
        </Button>
        <Button
          variant="destructive"
          className="h-11"
          disabled={pending || (account && confirmation !== "DELETE")}
          onClick={remove}
        >
          {pending
            ? "Deleting…"
            : failed
              ? "Try again"
              : account
                ? "Confirm deletion"
                : "Confirm removal"}
        </Button>
        {failed && (
          <p role="alert">Couldn’t delete your data. Please try again.</p>
        )}
      </SheetContent>
    </Sheet>
  );
}
