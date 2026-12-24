"use client";

// The chat page's state. Message and reply text live only in React state: never in
// URLs, storage, logs or query keys.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  getConversationApiConversationsConversationIdGet,
  listConversationsApiConversationsGet,
  type ConversationDetail,
  type ErrorPayload,
  type JobResult,
} from "@/lib/api";
import { streamChat, type ChatHttpError } from "@/lib/chat-stream";
import { guestSession } from "@/lib/session";

const UNAVAILABLE = "Chat is unavailable right now. You can still search jobs.";
const INTERRUPTED = "Connection interrupted";
const FULL = "This conversation is full. Start a new chat.";
const LIMIT = "You've reached today's chat limit. You can still search jobs.";
const STATUS: Record<string, string> = {
  search_jobs: "Searching jobs…",
  get_job_details: "Checking job details…",
  update_preferences: "Updating preferences…",
  save_job: "Saving job…",
  compare_jobs: "Comparing jobs…",
  get_saved_jobs: "Opening your saved jobs…",
  get_recommendations: "Finding recommendations…",
  update_profile: "Updating your profile…",
};

export type Notice = { text: string; search?: boolean };

export type Turn = {
  id: number;
  message: string;
  reply: string;
  /** "done" means no card for this reply is still on the way. */
  state: "streaming" | "done" | "unfinished";
  notice?: Notice;
  canRetry?: boolean;
  /** Set only when Try again must resend the same turn_key. */
  sameKey?: string;
  noMatches?: boolean;
  /** Jobs shown side by side under the reply, in this order. */
  compared?: number[];
  /** Ranked without the model or the embeddings. */
  degraded?: boolean;
  /** Turned away before it ran, so it is not part of the conversation. */
  refused?: boolean;
};

/** A first message whose conversation ID never arrived. */
type Orphan = { message: string; known: Set<string> | null };

const MAX_CANDIDATES = 5;

async function listConversations(signal: AbortSignal) {
  const { data } = await listConversationsApiConversationsGet({
    signal,
    throwOnError: true,
  });
  return data;
}

async function getConversation(id: string, signal: AbortSignal) {
  const { data } = await getConversationApiConversationsConversationIdGet({
    path: { conversation_id: id },
    signal,
    throwOnError: true,
  });
  return data;
}

/**
 * The conversation a failed first turn created: new since the send, holding that message
 * and nothing else. Null if there is none, or if more than one could be it.
 */
async function findOrphan({ message, known }: Orphan, signal: AbortSignal) {
  const all = await listConversations(signal);
  if (!known) return null;
  const fresh = all.filter((c) => !known.has(c.id));
  if (fresh.length > MAX_CANDIDATES) return null;
  const matches: string[] = [];
  for (const { id } of fresh) {
    const detail = await getConversation(id, signal);
    const sent = detail.messages.filter((m) => m.role === "user");
    if (sent.length === 1 && sent[0].content === message) matches.push(id);
  }
  return matches.length === 1 ? matches[0] : null;
}

function toTurns(detail: ConversationDetail): Turn[] {
  const turns: Turn[] = [];
  for (const m of detail.messages) {
    if (m.role === "user") {
      turns.push({
        id: m.id,
        message: m.content,
        reply: "",
        state: "done",
      });
      continue;
    }
    const turn = turns.at(-1);
    if (!turn) continue;
    turn.reply = m.content;
    turn.compared = m.compared_job_ids;
    if (m.status === "complete") continue;
    turn.canRetry = true;
    turn.notice = {
      text:
        m.status === "interrupted"
          ? INTERRUPTED
          : "Something went wrong. Please try again.",
    };
  }
  return turns;
}

export function useChat() {
  const client = useQueryClient();
  const session = useQuery({
    queryKey: ["private", "session"],
    queryFn: guestSession,
    gcTime: 0,
    retry: false,
  });
  const owner = session.data?.user.id;
  const conversations = useQuery({
    queryKey: ["private", "conversations", owner],
    queryFn: ({ signal }) => listConversations(signal),
    enabled: !!owner,
    gcTime: 0,
    retry: false,
  });

  const [conversationId, setConversationState] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [cards, setCards] = useState<ReadonlyMap<number, JobResult>>(new Map());
  const [closed, setClosed] = useState<ReadonlySet<number>>(new Set());
  const [draft, setDraft] = useState("");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [status, setStatus] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const [loading, setLoading] = useState<{
    id: string;
    failed: boolean;
  } | null>(null);

  const conversation = useRef<string | null>(null);
  const current = useRef<AbortController | null>(null);
  const orphan = useRef<Orphan | null>(null);
  const lastOwner = useRef<string | undefined>(undefined);
  const nextId = useRef(-1); // negative, so never a stored message ID

  const streaming = turns.at(-1)?.state === "streaming";

  function setConversation(id: string | null) {
    conversation.current = id;
    setConversationState(id);
  }

  function reset() {
    current.current?.abort();
    current.current = null;
    orphan.current = null;
    setConversation(null);
    setTurns([]);
    setCards(new Map());
    setClosed(new Set());
    setNotice(null);
    setStatus("");
    setAnnouncement("");
    setLoading(null);
  }

  function patch(id: number, change: Partial<Turn>) {
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...change } : t)));
  }

  /** Drop what a previous owner left on screen, keeping the message being sent. */
  function adopt(userId: string, keep: number) {
    if (lastOwner.current && lastOwner.current !== userId) {
      orphan.current = null;
      setConversation(null);
      setTurns((all) => all.filter((t) => t.id === keep));
      setCards(new Map());
      setClosed(new Set());
    }
    lastOwner.current = userId;
  }

  function refreshList() {
    void client.invalidateQueries({ queryKey: ["private", "conversations"] });
  }

  async function run(id: number, message: string, sameKey?: string) {
    const controller = new AbortController();
    const { signal } = controller;
    current.current?.abort();
    current.current = controller;
    patch(id, {
      state: "streaming",
      notice: undefined,
      canRetry: false,
      sameKey: undefined,
      noMatches: false,
      compared: undefined,
      degraded: false,
      refused: false,
    });
    setNotice(null);
    setStatus("");
    setAnnouncement("");

    const fail = (
      notice: string | Notice,
      rest: Partial<Turn> = { canRetry: true },
    ) => {
      setStatus("");
      patch(id, {
        state: "unfinished",
        notice: typeof notice === "string" ? { text: notice } : notice,
        ...rest,
      });
    };

    // The request goes out as this owner, who may not be the one on screen.
    const who = await guestSession().catch(() => null);
    if (signal.aborted) return;
    if (who) adopt(who.user.id, id);

    // A repeated key finds its own conversation; a new key would start a second one.
    if (!conversation.current && !sameKey) {
      if (orphan.current) {
        let found: string | null;
        try {
          found = await findOrphan(orphan.current, signal);
        } catch {
          if (!signal.aborted) fail(INTERRUPTED);
          return;
        }
        if (signal.aborted) return;
        orphan.current = null;
        if (found) setConversation(found);
      }
      if (!conversation.current) {
        const known = await listConversations(signal)
          .then((all) => new Set(all.map((c) => c.id)))
          .catch(() => null);
        if (signal.aborted) return;
        orphan.current = { message: message.replaceAll("\x00", ""), known };
      }
    }

    const key = sameKey ?? crypto.randomUUID();
    let reply = "";
    let searched = false;
    let found = 0;

    const onError = (error: ErrorPayload) => {
      const change: Partial<Turn> = reply ? { reply } : {};
      if (error.code === "llm_unavailable") {
        const notice = { text: UNAVAILABLE, search: true };
        fail(notice, { ...change, canRetry: true });
      } else if (error.code === "conversation_full") {
        fail(FULL, change);
      } else if (error.code === "rate_limited") {
        // Another reply is being written and nothing was stored under this key.
        fail(error.message, { ...change, canRetry: true, sameKey: key });
      } else {
        fail(error.message, { ...change, canRetry: true });
      }
    };

    const onHttpError = (error: ChatHttpError) => {
      setStatus("");
      if (error.status === 404 || error.code === "session_changed") {
        const changed = error.code === "session_changed";
        reset();
        setDraft((draft) => draft || message);
        setNotice({
          text: changed
            ? "Your session changed. Send your message again."
            : "Conversation not found.",
        });
        if (changed) {
          lastOwner.current = undefined;
          void client.invalidateQueries({ queryKey: ["private", "session"] });
        }
        refreshList();
        return;
      }
      const refused: Record<number, Notice> = {
        409: { text: FULL },
        422: { text: "Please shorten or rephrase your message." },
        429: { text: LIMIT, search: true },
      };
      const known = refused[error.status];
      if (!known) return fail(INTERRUPTED, { canRetry: true, sameKey: key });
      setDraft((draft) => draft || message);
      patch(id, { state: "unfinished", notice: known, refused: true });
    };

    const outcome = await streamChat(
      {
        message,
        turn_key: key,
        conversation_id: conversation.current,
      },
      {
        signal,
        onToken(text) {
          // The first token replaces what an earlier attempt left behind.
          reply += text;
          setStatus("");
          patch(id, { reply });
        },
        onToolStatus({ tool, state, label }) {
          if (tool === "search_jobs" && state === "done") searched = true;
          setStatus(state === "running" ? (STATUS[tool] ?? label) : "");
        },
        onJobs(items, gone, compared) {
          if (compared.length) patch(id, { compared });
          found += items.length;
          setClosed((all) => new Set([...all, ...gone]));
          setCards(
            (all) => new Map([...all, ...items.map((j) => [j.id, j] as const)]),
          );
        },
        onDone(done) {
          orphan.current = null;
          setConversation(done.conversation_id);
          setStatus("");
          patch(id, {
            reply,
            state: "done",
            noMatches: searched && found === 0,
            degraded: done.degraded,
          });
          setAnnouncement(reply);
        },
        onError,
        onHttpError,
        onOwnerChanged: (userId) => adopt(userId, id),
      },
    );
    if (outcome === "aborted") return;
    if (outcome === "dropped")
      fail(INTERRUPTED, { canRetry: true, sameKey: key });
    refreshList();
    // A renewed session may have a different owner.
    void client.invalidateQueries({ queryKey: ["private", "session"] });
  }

  function send() {
    const message = draft.trim();
    if (!message || streaming || loading) return;
    const id = nextId.current--;
    setDraft("");
    setTurns((all) => [
      ...all.filter((t) => !t.refused || t.reply),
      { id, message, reply: "", state: "streaming" },
    ]);
    void run(id, message);
  }

  function retry(turn: Turn) {
    if (!streaming) void run(turn.id, turn.message, turn.sameKey);
  }

  function stop() {
    current.current?.abort();
    setStatus("");
    // A stopped first turn has still created its conversation.
    refreshList();
    const last = turns.at(-1);
    if (last?.state === "streaming")
      patch(last.id, {
        state: "unfinished",
        notice: { text: INTERRUPTED },
        canRetry: true,
        sameKey: undefined,
      });
  }

  async function open(id: string) {
    if (streaming) refreshList();
    reset();
    if (!id) return;
    const controller = new AbortController();
    current.current = controller;
    setLoading({ id, failed: false });
    try {
      const detail = await getConversation(id, controller.signal);
      if (controller.signal.aborted) return;
      setConversation(detail.id);
      setTurns(toTurns(detail));
      setCards(new Map(detail.jobs.map((j) => [j.id, j])));
      setClosed(new Set(detail.closed_job_ids));
      setLoading(null);
    } catch {
      if (!controller.signal.aborted) setLoading({ id, failed: true });
    }
  }

  // Effects call the latest reset without resubscribing on every render.
  const resetRef = useRef(reset);
  useEffect(() => {
    resetRef.current = reset;
  });

  useEffect(() => {
    if (!owner) return;
    if (lastOwner.current && lastOwner.current !== owner) resetRef.current();
    lastOwner.current = owner;
  }, [owner]);

  useEffect(() => {
    const clear = () => {
      resetRef.current();
      setDraft("");
      const queryKey = ["private", "conversations"];
      void client.cancelQueries({ queryKey });
      client.setQueriesData({ queryKey }, []);
      client.removeQueries({ queryKey });
    };
    window.addEventListener("rk:private-data-cleared", clear);
    return () => {
      window.removeEventListener("rk:private-data-cleared", clear);
      current.current?.abort();
    };
  }, [client]);

  const sessionFailed = session.isError || session.data === null;
  const listFailed =
    !conversations.data && (sessionFailed || conversations.isError);
  function reloadList() {
    void (sessionFailed ? session.refetch() : conversations.refetch());
  }

  return {
    conversations: conversations.data ?? [],
    listFailed,
    reloadList,
    conversationId,
    turns,
    cards,
    closed,
    draft,
    setDraft,
    notice,
    status,
    announcement,
    loading,
    streaming,
    send,
    retry,
    stop,
    open,
  };
}
