import { expect, it, vi } from "vitest";
import { closeConnection, createConnection } from "../src/db/connection.js";
import { SelectiveContextEngine } from "../src/engine.js";
import type { AgentMessage } from "../src/openclaw-bridge.js";

it("reuses an unpersisted summary during SQLite write failures and saves it after recovery", async () => {
  const db = createConnection(":memory:");
  try {
    const sessionId = "summary-retry";
    const engine = new SelectiveContextEngine(db, {
      freshTailTurns: 1,
      dbPath: ":memory:",
      enabled: true,
    });
    const store = engine.getStore();
    const persist = vi.spyOn(store, "setTurnSummary");
    const summary = "Discussed choosing a database.";
    const summarize = vi.fn(async () => summary);
    engine.setSummarizeFn(summarize);
    const messages: AgentMessage[] = [
      { role: "user", content: "What database should we use?" },
      { role: "assistant", content: "PostgreSQL." },
      { role: "user", content: "How should we deploy it?" },
    ];
    await engine.bootstrap({ sessionId, messages });
    db.exec(`
      CREATE TRIGGER refuse_summary_write BEFORE UPDATE OF summary ON messages BEGIN
        SELECT RAISE(ABORT, 'summary write unavailable');
      END;
    `);

    const assemble = () => engine.assemble({ sessionId, messages });
    const [first, concurrent] = await Promise.all([assemble(), assemble()]);
    expect(first.messages[0].content).toContain(`Turn 1: ${summary}`);
    expect(concurrent.messages).toEqual(first.messages);
    expect(store.getTurnSummaries(sessionId)).toEqual([]);
    expect(persist).toHaveBeenCalledTimes(1);

    await engine.afterTurn({ sessionId });
    expect(store.getTurnSummaries(sessionId)).toEqual([]);
    expect(persist).toHaveBeenCalledTimes(2);
    expect(summarize).toHaveBeenCalledTimes(1);

    db.exec("DROP TRIGGER refuse_summary_write");
    const recovered = await assemble();
    expect(recovered.messages).toEqual(first.messages);
    expect(store.getTurnSummaries(sessionId)).toEqual([{ turnSeq: 1, summary }]);
    expect(persist).toHaveBeenCalledTimes(3);

    await assemble();
    expect(persist).toHaveBeenCalledTimes(3);
    expect(summarize).toHaveBeenCalledTimes(1);
  } finally {
    closeConnection(db);
  }
});
