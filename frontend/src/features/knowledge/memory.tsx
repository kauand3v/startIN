"use client";

import { Conversations } from "@/features/workspace/conversations";

export function Memory() {
  return (
    <>
      <p className="mb-6 max-w-2xl text-ivory-soft">
        An execution remembers only the conversation it belongs to: the objectives and results that came before it there. One started without a
        conversation starts from nothing. Deleting a conversation makes startIN forget it.
      </p>
      <Conversations />
    </>
  );
}
