"use client";

import { useRef } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";

export const composerId = "chat-message";

export function Composer({
  value,
  labelledBy,
  streaming,
  disabled,
  onChange,
  onSend,
  onStop,
}: {
  value: string;
  labelledBy: string;
  streaming: boolean;
  disabled: boolean;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
}) {
  const input = useRef<HTMLTextAreaElement>(null);
  // Send and Stop disable or disappear once used, so focus goes back to the input.
  function send() {
    onSend();
    input.current?.focus();
  }
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
    >
      <Textarea
        ref={input}
        id={composerId}
        aria-labelledby={labelledBy}
        rows={3}
        maxLength={2000}
        value={value}
        className="max-h-48 md:text-base"
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          // 229 is how some browsers report the Enter that ends IME composition.
          if (
            e.key !== "Enter" ||
            e.shiftKey ||
            e.nativeEvent.isComposing ||
            e.keyCode === 229
          )
            return;
          e.preventDefault();
          send();
        }}
      />
      <div className="flex justify-end gap-2">
        {streaming ? (
          <Button
            type="button"
            variant="outline"
            className="h-11 px-4"
            onClick={() => {
              onStop();
              input.current?.focus();
            }}
          >
            Stop
          </Button>
        ) : null}
        <Button
          type="submit"
          className="h-11 px-4"
          disabled={disabled || streaming || !value.trim()}
        >
          Send
        </Button>
      </div>
    </form>
  );
}
