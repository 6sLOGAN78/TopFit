"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { CircleAlert } from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  loginApiAuthLoginPost,
  logoutApiAuthLogoutPost,
  registerApiAuthRegisterPost,
} from "@/lib/api";
import { changeSession, guestSession } from "@/lib/session";

type Mode = "register" | "login";
const FAILED = "Something went wrong. Check your connection and try again.";
const TEXT = {
  register: {
    title: "Create an account",
    intro:
      "Your saved jobs, chats and preferences on this device move into the account, so you can use them on other devices.",
    submit: "Create account",
    busy: "Creating account…",
    other: "Log in instead",
  },
  login: {
    title: "Log in",
    intro:
      "Anything you saved as a guest on this device is added to your account.",
    submit: "Log in",
    busy: "Logging in…",
    other: "Create an account instead",
  },
} as const;

function waitText(response: Response | undefined) {
  const seconds = Number(response?.headers.get("retry-after"));
  if (!seconds) return "Too many attempts. Try again later.";
  const minutes = Math.ceil(seconds / 60);
  return `Too many attempts. Try again in ${minutes} ${minutes === 1 ? "minute" : "minutes"}.`;
}

export function AccountPanel() {
  const session = useQuery({
    queryKey: ["private", "session"],
    queryFn: guestSession,
    gcTime: 0,
    retry: false,
  });
  if (session.isPending)
    return (
      <>
        <h1 className="text-3xl leading-tight font-semibold text-balance sm:text-4xl">
          Account
        </h1>
        <p role="status">Loading your account</p>
      </>
    );
  if (!session.data)
    return (
      <>
        <h1 className="text-3xl leading-tight font-semibold text-balance sm:text-4xl">
          Account
        </h1>
        <Problem text="Couldn’t load your account." />
        <Button
          variant="outline"
          className="h-11 px-4"
          onClick={() => void session.refetch()}
        >
          Retry
        </Button>
      </>
    );
  const { email } = session.data.user;
  return email ? <SignedIn email={email} /> : <Credentials />;
}

function Problem({ text }: { text: string }) {
  return (
    <p role="alert" className="flex gap-2 text-sm text-destructive">
      <CircleAlert aria-hidden="true" className="size-4 shrink-0" />
      {text}
    </p>
  );
}

function SignedIn({ email }: { email: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const client = useQueryClient();
  const router = useRouter();
  // After signing up, the form that had focus is gone.
  useEffect(() => {
    if (document.activeElement === document.body) heading.current?.focus();
  }, []);

  async function logOut() {
    setBusy(true);
    setError("");
    const { error } = await logoutApiAuthLogoutPost().catch(() => ({
      error: true,
    }));
    if (error) {
      setBusy(false);
      setError(FAILED);
      return;
    }
    changeSession(client, null);
    router.replace("/");
  }

  return (
    <>
      <h1
        ref={heading}
        tabIndex={-1}
        className="text-3xl leading-tight font-semibold text-balance sm:text-4xl"
      >
        Account
      </h1>
      <p className="break-words">
        You’re logged in as <strong>{email}</strong>.
      </p>
      <p className="text-sm text-muted-foreground">
        To delete the account and everything in it, open Profile and choose
        “Delete all my data”.
      </p>
      <Button
        variant="outline"
        className="h-11 px-4"
        disabled={busy}
        onClick={() => void logOut()}
      >
        {busy ? "Logging out…" : "Log out"}
      </Button>
      {error && <Problem text={error} />}
    </>
  );
}

function Credentials() {
  const [mode, setMode] = useState<Mode>("register");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const client = useQueryClient();
  const router = useRouter();
  const text = TEXT[mode];
  const joining = mode === "register";

  function swap() {
    setMode(joining ? "login" : "register");
    setError("");
    heading.current?.focus();
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const call = joining ? registerApiAuthRegisterPost : loginApiAuthLoginPost;
    const { data, error, response } = await call({
      body: { email, password },
    }).catch(() => ({
      data: undefined,
      error: undefined,
      response: undefined,
    }));
    if (data) {
      setPassword("");
      changeSession(client, data, joining);
      if (!joining) router.replace("/feed");
      return;
    }
    setBusy(false);
    const status = response?.status;
    if (status === 429) setError(waitText(response));
    else if (status === 422) setError("Check your email and password.");
    else if (status === 401 || status === 409)
      setError(error?.error?.message ?? FAILED);
    else setError(FAILED);
  }

  return (
    <>
      <header className="space-y-2">
        <h1
          ref={heading}
          tabIndex={-1}
          className="text-3xl leading-tight font-semibold text-balance sm:text-4xl"
        >
          {text.title}
        </h1>
        <p className="text-sm text-muted-foreground">{text.intro}</p>
      </header>
      <form className="space-y-5" onSubmit={(e) => void submit(e)}>
        <div className="grid gap-2">
          <Label htmlFor="email" className="text-sm font-semibold">
            Email
          </Label>
          <Input
            id="email"
            name="email"
            type="email"
            autoComplete="username"
            required
            maxLength={254}
            className="h-11 text-base"
            aria-describedby={joining ? "email-hint" : undefined}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          {joining && (
            <p id="email-hint" className="text-sm text-muted-foreground">
              Used only to log you in. We don’t send email or check the address.
            </p>
          )}
        </div>
        <div className="grid gap-2">
          <Label htmlFor="password" className="text-sm font-semibold">
            Password
          </Label>
          <Input
            // A new field per mode, so password managers offer the right action.
            key={mode}
            id="password"
            name="password"
            type={shown ? "text" : "password"}
            autoComplete={joining ? "new-password" : "current-password"}
            required
            minLength={joining ? 10 : undefined}
            maxLength={128}
            className="h-11 text-base"
            aria-describedby="password-hint"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <label className="flex min-h-11 w-fit items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-primary"
              checked={shown}
              onChange={(e) => setShown(e.target.checked)}
            />
            Show password
          </label>
          <p id="password-hint" className="text-sm">
            {joining && "At least 10 characters. "}
            <strong>A forgotten password can’t be recovered</strong>
            {joining
              ? ", because we don’t send email. Keep it in a password manager."
              : "."}
          </p>
        </div>
        {error && <Problem text={error} />}
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" className="h-11 px-4" disabled={busy}>
            {busy ? text.busy : text.submit}
          </Button>
          <Button
            type="button"
            variant="ghost"
            className="h-11 px-4"
            disabled={busy}
            onClick={swap}
          >
            {text.other}
          </Button>
        </div>
      </form>
    </>
  );
}
