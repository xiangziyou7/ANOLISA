import { describe, it, expect, vi, beforeEach } from "vitest";

// Mock child_process the same way as commands.test.ts
vi.mock("child_process", () => {
  const sym = Symbol.for("nodejs.util.promisify.custom");
  const promisifiedFn = vi.fn();
  const fn = vi.fn();
  (fn as any)[sym] = promisifiedFn;
  return { execFile: fn };
});

import { execFile } from "child_process";
import {
  EnvironmentChecker,
  type EnvironmentCheckResult,
} from "../environment-check.js";

const promisifiedMock = (execFile as any)[
  Symbol.for("nodejs.util.promisify.custom")
] as ReturnType<typeof vi.fn>;

const probeFailures = [
  { label: "ENOENT", error: Object.assign(new Error("spawn ws-ckpt ENOENT"), { code: "ENOENT" }) },
  { label: "non-zero exit", error: Object.assign(new Error("command failed"), { code: 1 }) },
  {
    label: "timeout",
    error: Object.assign(new Error("command killed"), { code: null, killed: true, signal: "SIGTERM" }),
  },
];

describe("EnvironmentChecker", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  describe("check()", () => {
    it("probes ws-ckpt directly and passes when both probes succeed", async () => {
      promisifiedMock
        .mockResolvedValueOnce({ stdout: "ws-ckpt 0.1.0", stderr: "" })
        .mockResolvedValueOnce({ stdout: "ok", stderr: "" });
      const checker = new EnvironmentChecker();
      const r = await checker.check();
      expect(r.passed).toBe(true);
      expect(r.cliAvailable).toBe(true);
      expect(r.daemonRunning).toBe(true);
      expect(r.errors).toHaveLength(0);
      expect(promisifiedMock.mock.calls).toEqual([
        ["ws-ckpt", ["--version"], { timeout: 5000 }],
        ["ws-ckpt", ["status"], { timeout: 10000, encoding: "utf-8" }],
      ]);
    });

    it.each(probeFailures)("skips status when --version fails with $label", async ({ error }) => {
      promisifiedMock.mockRejectedValueOnce(error);
      const checker = new EnvironmentChecker();
      const r = await checker.check();
      expect(r.passed).toBe(false);
      expect(r.cliAvailable).toBe(false);
      expect(r.daemonRunning).toBe(false);
      expect(r.errors).toHaveLength(1);
      expect(r.errors[0]).toContain("CLI not found");
      expect(promisifiedMock).toHaveBeenCalledExactlyOnceWith("ws-ckpt", ["--version"], { timeout: 5000 });
    });

    it.each(probeFailures)("fails closed when status fails with $label", async ({ error }) => {
      promisifiedMock
        .mockResolvedValueOnce({ stdout: "ws-ckpt 0.1.0", stderr: "" })
        .mockRejectedValueOnce(error);
      const checker = new EnvironmentChecker();
      const r = await checker.check();
      expect(r.passed).toBe(false);
      expect(r.cliAvailable).toBe(true);
      expect(r.daemonRunning).toBe(false);
      expect(r.errors).toHaveLength(1);
      expect(r.errors[0]).toContain("daemon");
    });
  });

  describe("generateReport", () => {
    it("generates PASSED report", () => {
      const checker = new EnvironmentChecker();
      const result: EnvironmentCheckResult = {
        passed: true,
        cliAvailable: true,
        daemonRunning: true,
        errors: [],
        warnings: [],
      };
      const report = checker.generateReport(result);
      expect(report).toContain("PASSED");
      expect(report).toContain("OK");
    });

    it("generates FAILED report with errors", () => {
      const checker = new EnvironmentChecker();
      const result: EnvironmentCheckResult = {
        passed: false,
        cliAvailable: false,
        daemonRunning: false,
        errors: ["CLI not found"],
        warnings: [],
      };
      const report = checker.generateReport(result);
      expect(report).toContain("FAILED");
      expect(report).toContain("NOT FOUND");
      expect(report).toContain("CLI not found");
    });

    it("includes warnings section", () => {
      const checker = new EnvironmentChecker();
      const result: EnvironmentCheckResult = {
        passed: true,
        cliAvailable: true,
        daemonRunning: true,
        errors: [],
        warnings: ["some warning"],
      };
      const report = checker.generateReport(result);
      expect(report).toContain("Warnings:");
      expect(report).toContain("some warning");
    });

    it("omits warnings section when empty", () => {
      const checker = new EnvironmentChecker();
      const result: EnvironmentCheckResult = {
        passed: true,
        cliAvailable: true,
        daemonRunning: true,
        errors: [],
        warnings: [],
      };
      const report = checker.generateReport(result);
      expect(report).not.toContain("Warnings:");
    });
  });
});
