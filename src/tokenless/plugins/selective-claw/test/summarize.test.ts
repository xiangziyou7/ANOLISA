import { describe, it, expect } from "vitest";
import { createSummarizer, fallbackSummary } from "../src/summarize.js";
import type { RuntimeLlmCompleteFn } from "../src/summarize.js";

describe("fallbackSummary", () => {
  it.each(["hello world", "", "\u{20BB7}"])("returns %j as-is", (text) => {
    expect(fallbackSummary(text)).toBe(text);
  });

  it("truncates long text to 80 chars", () => {
    const long = "a".repeat(200);
    const result = fallbackSummary(long);
    expect(result).toBe("a".repeat(80) + "...");
  });

  it("strips role prefix", () => {
    expect(fallbackSummary("user: what is the plan?")).toBe("what is the plan?");
  });

  it("uses first non-empty line", () => {
    expect(fallbackSummary("\n\nuser: hello\nassistant: hi")).toBe("hello");
  });

  it("does not split a UTF-16 surrogate pair at the 80-unit boundary", () => {
    const head = "x".repeat(79);
    const result = fallbackSummary("user: " + head + "\u{20BB7}rest");
    expect(result).toBe(head + "...");
    expect(result.slice(0, -3)).toHaveLength(79);
    expect(result.charCodeAt(78)).toBe(0x78);
    expect(result.charCodeAt(79)).toBe(0x2e);
  });

  it("keeps both UTF-16 code units of a supplementary character within the budget", () => {
    const head = "x".repeat(78) + "\u{20BB7}";
    expect(fallbackSummary(head)).toBe(head);
    const result = fallbackSummary(head + "rest");
    expect(result).toBe(head + "...");
    expect(result.slice(0, -3)).toHaveLength(80);
    expect(result.charCodeAt(78)).toBe(0xd842);
    expect(result.charCodeAt(79)).toBe(0xdfb7);
  });
});

describe("createSummarizer", () => {
  it("returns LLM result when successful", async () => {
    const mockLlm: RuntimeLlmCompleteFn = async () => ({
      text: "Discussed database selection and chose PostgreSQL.",
    });
    const summarize = createSummarizer(mockLlm);
    const result = await summarize("user: what database?\nassistant: PostgreSQL");
    expect(result).toBe("Discussed database selection and chose PostgreSQL.");
  });

  it("falls back when LLM returns empty", async () => {
    const mockLlm: RuntimeLlmCompleteFn = async () => ({ text: "" });
    const summarize = createSummarizer(mockLlm);
    const result = await summarize("user: hello world");
    expect(result).toBe("hello world");
  });

  it("falls back when LLM throws", async () => {
    const mockLlm: RuntimeLlmCompleteFn = async () => {
      throw new Error("LLM unavailable");
    };
    const summarize = createSummarizer(mockLlm);
    const result = await summarize("user: hello world");
    expect(result).toBe("hello world");
  });
});
