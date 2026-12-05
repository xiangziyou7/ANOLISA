/**
 * ws-ckpt OpenClaw Plugin entry point.
 *
 * Exports {@link register} lifecycle function that the OpenClaw runtime
 * calls when loading the plugin via `register(api)`.
 *
 * The plugin registers:
 * - 7 tools: ws-ckpt-checkpoint, ws-ckpt-rollback,
 *   ws-ckpt-list, ws-ckpt-delete, ws-ckpt-diff, ws-ckpt-status, ws-ckpt-config
 * - 3 hooks: message_received, agent_end, session_start
 */

import { PluginConfigManager } from "./config.js";
import { EnvironmentChecker } from "./environment-check.js";
import { BtrfsManager } from "./btrfs-manager.js";
import { loadPersistedConfig } from "./persist.js";
import {
  definePluginEntry,
  type OpenClawPluginApi,
} from "../types-shim.js";
import { pluginState, cwdInsideWorkspace, cwdInsideWorkspaceReason } from "./state.js";
import { registerTools } from "./tool-registry.js";
import { registerHooks } from "./hooks.js";
import { ensureToolsAllowlist } from "./whitelist.js";

// ---------------------------------------------------------------------------
// register() — main entry point called by OpenClaw runtime
// ---------------------------------------------------------------------------

let registrationGeneration = 0;

/**
 * Register the ws-ckpt plugin.
 *
 * Called by the OpenClaw runtime when the plugin is loaded. Performs
 * configuration loading, environment checks, workspace initialization,
 * and registers tools and hooks with the OpenClaw API.
 *
 * @param api - Plugin API provided by the OpenClaw runtime.
 */
function register(api: OpenClawPluginApi): void {
  const generation = ++registrationGeneration;
  pluginState.environmentReady = false;
  pluginState.manager = null;
  pluginState.pluginApi = api;

  // ------------------------------------------------------------------
  // 1. Load and validate configuration
  // ------------------------------------------------------------------
  const configManager = new PluginConfigManager(loadPersistedConfig());
  const validation = configManager.validate();
  // Keep object identity stable across reloads so stale hook closures stay live.
  const fresh = configManager.getConfig();
  const config = pluginState.resolvedConfig
    ? Object.assign(pluginState.resolvedConfig, fresh)
    : (pluginState.resolvedConfig = fresh);

  if (!validation.valid) {
    api.logger?.warn?.(
      `Configuration errors: ${validation.errors.join(", ")}`,
    );
  }

  // ------------------------------------------------------------------
  // 2. Check the environment and initialize the workspace
  // ------------------------------------------------------------------
  // Re-check environment on every register (daemon may start/stop between reloads).
  void (async () => {
    const checker = new EnvironmentChecker();
    const envResult = await checker.check();
    if (generation !== registrationGeneration) return;

    if (!envResult.passed) {
      const missing: string[] = [];
      if (!envResult.cliAvailable) missing.push("ws-ckpt CLI not found");
      if (!envResult.daemonRunning) missing.push("daemon not running");
      console.warn(
        `[ws-ckpt] Degraded mode: ${missing.join(", ")}`,
      );
      return;
    }

    while (generation === registrationGeneration) {
      const workspace = config.workspace;
      const cwdCheck = cwdInsideWorkspace(workspace);
      if (cwdCheck.inside) {
        console.warn(`[ws-ckpt] Refusing: ${cwdInsideWorkspaceReason(cwdCheck.cwd, workspace)}`);
        return;
      }
      // Isolate workspace and cache updates until this registration can publish them.
      const manager = new BtrfsManager(config);
      let ready: boolean;
      try {
        ready = await manager.ensureWorkspace(workspace);
      } catch (err) {
        if (workspace !== config.workspace) continue;
        throw err;
      }
      if (generation !== registrationGeneration) return;
      // The config tool remains available while registration is in progress.
      if (workspace !== config.workspace) continue;
      if (!ready) {
        console.warn(
          `[ws-ckpt] Degraded mode: workspace setup failed (${workspace})`,
        );
        return;
      }
      pluginState.manager = manager;
      pluginState.environmentReady = true;
      return;
    }
  })().catch((err: unknown) => {
    if (generation !== registrationGeneration) return;
    console.warn(
      `[ws-ckpt] Degraded mode: initialization failed (${config.workspace}):`,
      err instanceof Error ? err.message : String(err),
    );
  });

  // ------------------------------------------------------------------
  // 3. Warn if ws-ckpt tools are missing from the active allowlist
  //    (entries are written at install time, never from register())
  // ------------------------------------------------------------------
  ensureToolsAllowlist(api);

  // ------------------------------------------------------------------
  // 4. Register tools
  // ------------------------------------------------------------------
  registerTools(api);

  // ------------------------------------------------------------------
  // 5. Register hooks
  // ------------------------------------------------------------------
  registerHooks(api, config);

  // ------------------------------------------------------------------
  // Done
  // ------------------------------------------------------------------
  // Registration complete — config available via ws-ckpt-config tool
}

// ---------------------------------------------------------------------------
// Plugin entry definition + exports
// ---------------------------------------------------------------------------

export default definePluginEntry({
  id: "ws-ckpt",
  name: "ws-ckpt",
  register,
});

export { register };

// Re-export components for external consumers
export { BtrfsManager } from "./btrfs-manager.js";
export { CommandExecutor } from "./commands.js";
export { CrontabManager } from "./cron.js";
export { SnapshotStore } from "./snapshot-store.js";
export { PluginConfigManager, DEFAULT_CONFIG } from "./config.js";
export { loadPersistedConfig, persistConfig } from "./persist.js";
export { EnvironmentChecker } from "./environment-check.js";
export type {
  PluginConfig,
  SnapshotInfo,
  CheckpointResult,
  RollbackResult,
  StatusReport,
  CleanupResult,
  CommandOutput,
} from "./types.js";
