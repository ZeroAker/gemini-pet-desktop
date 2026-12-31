/**
 * Thin orchestrator facade for guarded local desktop actions (Tier 0/1/2).
 * Public API: { sanitizeActionsConfig, createLocalActionsService }.
 * Invariant: Actions execute sequentially (max 6 per batch) so Tier 2 dialogs never stack.
 */
const { dialog } = require('electron');
const fs = require('node:fs');
const { sanitizeActionsConfig } = require('./lib/actions/policy');
const { executeClipboard, executeFiles } = require('./lib/actions/clipboard-files');
const { executeAppControl, executePowerShellTool } = require('./lib/actions/app-shell');
const { executeGuiAction } = require('./lib/actions/gui-input');

function createLocalActionsService({ getConfig, saveConfig, getMainWindow, getVisionService, documentsDir, userDataDir, onProgress }) {
  let lastGuiDisplayId = null;

  function getActionsConfig() {
    return sanitizeActionsConfig(getConfig(), documentsDir);
  }

  function updateActionsConfig(rawNext) {
    const sanitized = sanitizeActionsConfig(rawNext, documentsDir);
    saveConfig(sanitized);
    return sanitized;
  }

  function reportProgress(payload) {
    if (typeof onProgress === 'function') {
      try {
        onProgress(payload);
      } catch {
        // ignore progress UI error
      }
    }
  }

  async function confirmTier2Action({ tool, actionLabel, detail, reason }) {
    const win = getMainWindow();
    const msgBoxOpts = {
      type: 'warning',
      buttons: ['❌ 拒絕', '✅ 批准執行'],
      defaultId: 0,
      cancelId: 0,
      noLink: true,
      title: 'Gemini 桌寵 · 高風險本機操作確認 (Tier 2)',
      message: `桌寵請求執行：${actionLabel || tool}`,
      detail: [
        reason ? `原因：${reason}` : '',
        detail ? `內容：\n${detail}` : '',
        '\n請確認指令安全後再批准執行。',
      ]
        .filter(Boolean)
        .join('\n'),
    };
    const res = win && !win.isDestroyed()
      ? await dialog.showMessageBox(win, msgBoxOpts)
      : await dialog.showMessageBox(msgBoxOpts);
    return res.response === 1;
  }

  async function executeSingleAction(actionItem, cfg) {
    const callId = String(actionItem?.call_id || '');
    const tool = String(actionItem?.tool || '');
    const args = actionItem?.args && typeof actionItem.args === 'object' ? actionItem.args : {};

    reportProgress({ call_id: callId, tool, status: 'running' });

    let result;
    try {
      if (tool === 'pc_clipboard') {
        result = await executeClipboard(args);
      } else if (tool === 'pc_files') {
        result = await executeFiles(args, cfg, { userDataDir, confirmTier2Action });
      } else if (tool === 'pc_app_control') {
        result = await executeAppControl(args, cfg, { confirmTier2Action });
      } else if (tool === 'pc_run_powershell') {
        result = await executePowerShellTool(args, cfg, { userDataDir, confirmTier2Action });
      } else if (tool === 'pc_gui_action') {
        result = await executeGuiAction(args, cfg, {
          getMainWindow,
          getLastGuiDisplayId: () => lastGuiDisplayId,
          confirmTier2Action,
        });
      } else if (tool === 'pc_look_at_screen') {
        const visionSvc = getVisionService();
        if (!visionSvc) {
          result = { ok: false, error: '本機視覺服務未初始化' };
        } else {
          const wantsGuiImage = Boolean(args.for_gui && cfg.guiEnabled);
          result = await visionSvc.captureScreenContext({
            mode: 'local_vlm',
            forceImage: wantsGuiImage,
            userPrompt: String(args.prompt || '請描述目前電腦畫面狀況'),
          });
          if (result && result.ok && result.display && result.display.id !== undefined) {
            lastGuiDisplayId = result.display.id;
          }
        }
      } else {
        result = { ok: false, error: `未知本機工具：${tool}` };
      }
    } catch (err) {
      result = { ok: false, error: err instanceof Error ? err.message : String(err) };
    }

    reportProgress({ call_id: callId, tool, status: result.ok ? 'done' : 'failed', result });
    return { call_id: callId, tool, result };
  }

  async function executePendingActions(actions) {
    const cfg = getActionsConfig();
    if (!cfg.enabled) {
      return (Array.isArray(actions) ? actions : []).map((a) => ({
        call_id: String(a?.call_id || ''),
        tool: String(a?.tool || ''),
        result: { ok: false, disabled: true, error: '使用者尚未在設定開啟「允許桌寵操控電腦」' },
      }));
    }

    if (!fs.existsSync(cfg.workspaceDir)) {
      fs.mkdirSync(cfg.workspaceDir, { recursive: true });
    }

    const list = Array.isArray(actions) ? actions.slice(0, 6) : [];
    const results = [];
    for (const item of list) {
      // Sequential execution ensures Tier 2 confirmation dialogs appear one at a time
      results.push(await executeSingleAction(item, cfg));
    }
    return results;
  }

  return {
    getActionsConfig,
    updateActionsConfig,
    executePendingActions,
  };
}

module.exports = {
  sanitizeActionsConfig,
  createLocalActionsService,
};
