"use client";

import { ChatJobs } from "@/components/chat/chat-jobs";
import { Composer, composerId } from "@/components/chat/composer";
import {
  ChatNotice,
  Transcript,
  focusById,
  replyText,
} from "@/components/chat/transcript";
import { useChat } from "@/components/chat/use-chat";
import { Button } from "@/components/ui/button";

// "Try again" disappears once used, so focus moves to the control it belongs to.
const focusOn = (id: string) => document.getElementById(id)?.focus();

export default function Chat() {
  const chat = useChat();
  const { conversations, conversationId, cards, loading } = chat;
  const selected = loading?.id ?? conversationId ?? "";
  return (
    <div className="mx-auto grid w-full max-w-[1200px] grid-cols-[minmax(0,1fr)] items-start gap-6 px-4 py-8 md:px-8 min-[960px]:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div className="flex min-w-0 flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <select
            id="chat-select"
            aria-label="Conversation"
            value={selected}
            onChange={(e) => void chat.open(e.target.value)}
            className="h-11 min-w-0 flex-1 rounded-lg border border-input bg-background px-2 text-base"
          >
            <option value="">New chat</option>
            {selected && !conversations.some((c) => c.id === selected) ? (
              <option value={selected}>Current chat</option>
            ) : null}
            {conversations.map((c) => (
              <option key={c.id} value={c.id}>
                {c.title || "Untitled chat"}
              </option>
            ))}
          </select>
          <Button
            variant="outline"
            className="h-11 px-4"
            onClick={() => void chat.open("")}
          >
            New chat
          </Button>
        </div>
        {chat.listFailed ? (
          <ChatNotice
            notice={{ text: "Couldn’t load your chats" }}
            onRetry={() => {
              chat.reloadList();
              focusOn("chat-select");
            }}
          />
        ) : null}
        <h1
          id="chat-heading"
          className="text-3xl leading-tight font-semibold text-balance sm:text-4xl"
        >
          What kind of job are you looking for?
        </h1>
        {loading && !loading.failed ? (
          <>
            <p role="status">Loading chat…</p>
            <div
              aria-hidden="true"
              className="h-32 rounded-xl bg-surface motion-safe:animate-pulse"
            />
          </>
        ) : null}
        {loading?.failed ? (
          <ChatNotice
            notice={{ text: "Couldn’t load this chat" }}
            onRetry={() => {
              void chat.open(loading.id);
              focusOn("chat-select");
            }}
          />
        ) : null}
        <Transcript
          turns={chat.turns}
          cards={cards}
          closed={chat.closed}
          onRetry={(turn) => {
            chat.retry(turn);
            focusOn(composerId);
          }}
        />
        <p
          role="status"
          className="text-sm text-muted-foreground empty:sr-only"
        >
          {chat.status}
        </p>
        <p role="status" className="sr-only">
          {replyText(chat.announcement, cards)}
        </p>
        {chat.notice ? <ChatNotice notice={chat.notice} /> : null}
        <Composer
          value={chat.draft}
          labelledBy="chat-heading"
          streaming={chat.streaming}
          disabled={!!loading}
          onChange={chat.setDraft}
          onSend={chat.send}
          onStop={chat.stop}
        />
        {cards.size > 0 ? (
          <a
            href="#chat-jobs"
            onClick={(e) => focusById(e, "chat-jobs")}
            className="flex min-h-11 items-center self-start rounded-md text-sm font-semibold text-primary underline underline-offset-4"
          >
            View jobs ({cards.size})
          </a>
        ) : null}
      </div>
      <ChatJobs cards={cards} closed={chat.closed} />
    </div>
  );
}
