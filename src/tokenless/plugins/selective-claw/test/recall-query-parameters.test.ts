import { expect, it } from "vitest";
import { closeConnection, createConnection } from "../src/db/connection.js";
import { runMigrations } from "../src/db/migration.js";
import { executeExpandTurn } from "../src/recall-tool.js";
import { MessageStore } from "../src/store/message-store.js";

it("expands 40,000 distinct turn IDs in request order with session isolation", () => {
  const db = createConnection(":memory:");
  try {
    runMigrations(db);
    const store = new MessageStore(db);
    const rows = [
      { sessionId: "s1", seq: 4, turnSeq: 40_000, role: "assistant", content: "later answer" },
      { sessionId: "s1", seq: 1, turnSeq: 1, role: "user", content: "first question" },
      { sessionId: "s1", seq: 3, turnSeq: 40_000, role: "user", content: "later question" },
      { sessionId: "s1", seq: 5, turnSeq: 40_001, role: "user", content: "unrequested" },
      { sessionId: "s2", seq: 1, turnSeq: 40_000, role: "user", content: "other session" },
      { sessionId: "s2", seq: 2, turnSeq: 2, role: "user", content: "only in other session" },
    ] as const;
    for (const row of rows) store.createMessage({ ...row, tokenCount: 3 });

    const requested = [40_000, 1, 40_000, ...Array.from({ length: 39_998 }, (_, i) => i + 2)];
    expect(executeExpandTurn(store, "s1", requested)).toEqual({
      found: 2,
      turns: [
        {
          turnSeq: 40_000,
          messages: [
            { seq: 3, role: "user", content: "later question" },
            { seq: 4, role: "assistant", content: "later answer" },
          ],
        },
        { turnSeq: 1, messages: [{ seq: 1, role: "user", content: "first question" }] },
      ],
    });
  } finally {
    closeConnection(db);
  }
});
