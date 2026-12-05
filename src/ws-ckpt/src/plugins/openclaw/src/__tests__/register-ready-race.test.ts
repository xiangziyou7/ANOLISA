import { resolve } from "node:path";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { register, CommandExecutor, CrontabManager, EnvironmentChecker } from "../index.js";
import { handleConfig, handleListCheckpoints } from "../handlers.js";
import * as persistedConfig from "../persist.js";
import { pluginState, UNAVAILABLE_MSG } from "../state.js";
import type { CommandOutput } from "../types.js";
import * as whitelist from "../whitelist.js";
import type { OpenClawPluginApi } from "../../types-shim.js";

const ok: CommandOutput = { exitCode: 0, stdout: "", stderr: "" };
const failed: CommandOutput = { exitCode: 1, stdout: "", stderr: "setup failed" };
const snapshots: CommandOutput = {
  ...ok,
  stdout: '[{"snapshot":"daily","created_at":"2026-10-05T12:00:00Z"}]',
};
const olderWorkspace = resolve("register-older-workspace");
const newerWorkspace = resolve("register-newer-workspace");

const api: OpenClawPluginApi = {
  id: "ws-ckpt",
  name: "ws-ckpt",
  source: "test",
  registrationMode: "full",
  config: { tools: { allow: whitelist.WS_CKPT_TOOL_NAMES } },
  logger: { info() {}, warn() {}, error() {}, debug() {} },
  runtime: { agent: { resolveAgentWorkspaceDir: () => olderWorkspace } },
  registerTool() {},
  registerHook() {},
  resolvePath: resolve,
  on() {},
};

function deferredOutput() {
  let finish!: (output: CommandOutput) => void;
  const promise = new Promise<CommandOutput>((resolve) => { finish = resolve; });
  return { promise, finish };
}

function settleRegistration(): Promise<void> {
  return new Promise((resolve) => setImmediate(resolve));
}

describe("register() environmentReady ordering", () => {
  let previousState: typeof pluginState;

  beforeEach(() => {
    previousState = { ...pluginState };
    Object.assign(pluginState, {
      manager: null,
      environmentReady: false,
      resolvedConfig: null,
      pluginApi: null,
    });
    vi.spyOn(persistedConfig, "loadPersistedConfig")
      .mockReturnValueOnce({ workspace: olderWorkspace })
      .mockReturnValue({ workspace: newerWorkspace });
    vi.spyOn(whitelist, "ensureToolsAllowlist").mockImplementation(() => {});
    vi.spyOn(EnvironmentChecker.prototype, "check").mockResolvedValue({
      passed: true,
      cliAvailable: true,
      daemonRunning: true,
      errors: [],
      warnings: [],
    });
    vi.spyOn(CommandExecutor.prototype, "init").mockResolvedValue(failed);
    vi.spyOn(CommandExecutor.prototype, "list").mockResolvedValue(snapshots);
  });

  afterEach(() => {
    Object.assign(pluginState, previousState);
    vi.restoreAllMocks();
  });

  it("keeps tools unavailable until the manager finishes workspace setup", async () => {
    const status = deferredOutput();
    const list = deferredOutput();
    const statusCall = vi.spyOn(CommandExecutor.prototype, "status").mockReturnValue(status.promise);
    vi.mocked(CommandExecutor.prototype.list).mockReturnValueOnce(list.promise);
    register(api);
    await Promise.resolve();
    expect(statusCall).toHaveBeenCalledWith(olderWorkspace);
    expect(await handleListCheckpoints()).toEqual({ text: UNAVAILABLE_MSG, isError: true });

    status.finish(ok);
    await settleRegistration();
    expect(CommandExecutor.prototype.list).toHaveBeenCalledWith(olderWorkspace, "json");
    expect(await handleListCheckpoints()).toEqual({ text: UNAVAILABLE_MSG, isError: true });

    list.finish(snapshots);
    await settleRegistration();
    expect(pluginState.environmentReady).toBe(true);
    expect(pluginState.manager?.getWorkspacePath()).toBe(olderWorkspace);
    expect((await handleListCheckpoints()).isError).toBe(false);
  });

  it.each([false, true])(
    "keeps the latest registration result when it finishes first (success=%s)",
    async (newerSucceeded: boolean) => {
      const older = deferredOutput();
      const newer = deferredOutput();
      const statusCall = vi.spyOn(CommandExecutor.prototype, "status")
        .mockReturnValueOnce(older.promise)
        .mockReturnValueOnce(newer.promise);

      register(api);
      await Promise.resolve();
      register(api);
      await Promise.resolve();
      expect(statusCall.mock.calls).toEqual([[olderWorkspace], [newerWorkspace]]);

      newer.finish(newerSucceeded ? ok : failed);
      await settleRegistration();
      expect(pluginState.environmentReady).toBe(newerSucceeded);
      const currentManager = pluginState.manager;

      older.finish(newerSucceeded ? failed : ok);
      await settleRegistration();
      expect(pluginState.environmentReady).toBe(newerSucceeded);
      expect(pluginState.resolvedConfig?.workspace).toBe(newerWorkspace);
      expect(pluginState.manager).toBe(currentManager);
      if (newerSucceeded) {
        expect(currentManager?.getWorkspacePath()).toBe(newerWorkspace);
        expect(currentManager?.getStore().count).toBe(1);
      } else {
        expect(currentManager).toBeNull();
        expect(await handleListCheckpoints()).toEqual({ text: UNAVAILABLE_MSG, isError: true });
      }
    },
  );

  it("initializes the newly configured workspace when the config tool runs during setup", async () => {
    const older = deferredOutput();
    const status = vi.spyOn(CommandExecutor.prototype, "status")
      .mockReturnValueOnce(older.promise)
      .mockResolvedValueOnce(ok);
    vi.spyOn(CrontabManager, "migrate").mockResolvedValue([]);
    vi.spyOn(persistedConfig, "persistConfig").mockReturnValue("");

    register(api);
    await Promise.resolve();
    expect(status).toHaveBeenCalledWith(olderWorkspace);
    expect((await handleConfig("update", "workspace", newerWorkspace)).isError).toBe(false);
    expect(pluginState.environmentReady).toBe(false);

    older.finish(ok);
    await settleRegistration();
    expect(status.mock.calls).toEqual([[olderWorkspace], [newerWorkspace]]);
    expect(pluginState.environmentReady).toBe(true);
    expect(pluginState.manager?.getWorkspacePath()).toBe(newerWorkspace);
  });

  it("stays unavailable and reports a rejected environment check", async () => {
    vi.mocked(EnvironmentChecker.prototype.check).mockRejectedValueOnce(new Error("check failed"));
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    register(api);
    await settleRegistration();
    expect(pluginState.manager).toBeNull();
    expect(await handleListCheckpoints()).toEqual({ text: UNAVAILABLE_MSG, isError: true });
    expect(warn).toHaveBeenCalledWith(expect.stringContaining("initialization failed"), "check failed");
  });

  it("withdraws readiness synchronously when re-registering an active plugin", async () => {
    const pending = deferredOutput();
    vi.spyOn(CommandExecutor.prototype, "status")
      .mockResolvedValueOnce(ok)
      .mockReturnValueOnce(pending.promise);
    register(api);
    await settleRegistration();
    expect(pluginState.environmentReady).toBe(true);

    register(api);
    expect(pluginState.environmentReady).toBe(false);
    expect(await handleListCheckpoints()).toEqual({ text: UNAVAILABLE_MSG, isError: true });

    pending.finish(ok);
    await settleRegistration();
    expect(pluginState.environmentReady).toBe(true);
    expect(pluginState.manager?.getWorkspacePath()).toBe(newerWorkspace);
  });
});
