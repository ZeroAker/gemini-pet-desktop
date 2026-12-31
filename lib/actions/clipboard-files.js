/**
 * Clipboard and guarded filesystem action executors for local desktop tools.
 * Public API: { executeClipboard, executeFiles }.
 * Invariant: All file paths pass resolveSafePath/isHardBlockedPath; out-of-workspace writes and deletes require Tier 2 confirmation.
 */
const { clipboard } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const { isHardBlockedPath, isPathInside, resolveSafePath } = require('./policy');

async function executeClipboard(args) {
  const action = String(args.action || 'read').toLowerCase();
  if (action === 'read') {
    const text = clipboard.readText();
    return { ok: true, tier: 0, text: text.slice(0, 4000), truncated: text.length > 4000 };
  }
  if (action === 'write') {
    const text = String(args.text ?? '');
    clipboard.writeText(text);
    return { ok: true, tier: 1, written_length: text.length };
  }
  return { ok: false, error: `不支援的剪貼簿動作：${action}` };
}

async function executeFiles(args, cfg, { userDataDir, confirmTier2Action }) {
  const action = String(args.action || 'list').toLowerCase();
  const targetPath = resolveSafePath(args.path, cfg.workspaceDir);
  const blocked = isHardBlockedPath(targetPath, userDataDir);
  if (blocked) {
    return { ok: false, blocked: true, error: blocked };
  }

  const inWorkspace = isPathInside(targetPath, cfg.workspaceDir);

  if (action === 'list') {
    if (!fs.existsSync(targetPath)) {
      if (inWorkspace) {
        fs.mkdirSync(targetPath, { recursive: true });
      } else {
        return { ok: false, error: `找不到目錄：${targetPath}` };
      }
    }
    const stat = fs.statSync(targetPath);
    if (!stat.isDirectory()) {
      return { ok: false, error: `目標不是資料夾：${targetPath}` };
    }
    const entries = fs.readdirSync(targetPath, { withFileTypes: true }).slice(0, 80).map((e) => ({
      name: e.name,
      type: e.isDirectory() ? 'dir' : 'file',
    }));
    return { ok: true, tier: 0, path: targetPath, count: entries.length, entries };
  }

  if (action === 'read') {
    if (!fs.existsSync(targetPath)) {
      return { ok: false, error: `找不到檔案：${targetPath}` };
    }
    const stat = fs.statSync(targetPath);
    if (stat.isDirectory()) {
      return { ok: false, error: '目標是資料夾，請改用 list' };
    }
    if (stat.size > 512 * 1024) {
      return { ok: false, error: `檔案過大 (${Math.round(stat.size / 1024)} KB)，限讀取 512 KB 以內文字檔` };
    }
    const content = fs.readFileSync(targetPath, 'utf8');
    return { ok: true, tier: 0, path: targetPath, content: content.slice(0, 6000), truncated: content.length > 6000 };
  }

  if (action === 'mkdir') {
    if (!inWorkspace) {
      const approved = await confirmTier2Action({
        tool: 'pc_files',
        actionLabel: '在工作區外建立資料夾',
        detail: targetPath,
        reason: String(args.reason || '建立指定資料夾'),
      });
      if (!approved) return { ok: false, rejected: true, error: '使用者拒絕建立資料夾' };
    }
    fs.mkdirSync(targetPath, { recursive: true });
    return { ok: true, tier: inWorkspace ? 1 : 2, path: targetPath };
  }

  if (action === 'write') {
    const content = String(args.content ?? '');
    if (!inWorkspace) {
      const approved = await confirmTier2Action({
        tool: 'pc_files',
        actionLabel: '在工作區外寫入或覆寫檔案',
        detail: `路徑：${targetPath}\n長度：${content.length} 字元`,
        reason: String(args.reason || '寫入檔案內容'),
      });
      if (!approved) return { ok: false, rejected: true, error: '使用者拒絕寫入檔案' };
    }
    fs.mkdirSync(path.dirname(targetPath), { recursive: true });
    fs.writeFileSync(targetPath, content, 'utf8');
    return { ok: true, tier: inWorkspace ? 1 : 2, path: targetPath, bytes: Buffer.byteLength(content, 'utf8') };
  }

  if (action === 'move') {
    const destPath = resolveSafePath(args.dest_path, cfg.workspaceDir);
    const destBlocked = isHardBlockedPath(destPath, userDataDir);
    if (destBlocked) return { ok: false, blocked: true, error: destBlocked };
    if (!fs.existsSync(targetPath)) return { ok: false, error: `找不到來源路徑：${targetPath}` };

    const bothInWorkspace = inWorkspace && isPathInside(destPath, cfg.workspaceDir);
    if (!bothInWorkspace) {
      const approved = await confirmTier2Action({
        tool: 'pc_files',
        actionLabel: '搬移／重新命名工作區外檔案',
        detail: `來源：${targetPath}\n目標：${destPath}`,
        reason: String(args.reason || '搬移檔案'),
      });
      if (!approved) return { ok: false, rejected: true, error: '使用者拒絕搬移檔案' };
    }
    fs.mkdirSync(path.dirname(destPath), { recursive: true });
    fs.renameSync(targetPath, destPath);
    return { ok: true, tier: bothInWorkspace ? 1 : 2, from: targetPath, to: destPath };
  }

  if (action === 'delete') {
    if (!fs.existsSync(targetPath)) return { ok: false, error: `找不到檔案：${targetPath}` };
    const approved = await confirmTier2Action({
      tool: 'pc_files',
      actionLabel: '永久刪除檔案或資料夾',
      detail: targetPath,
      reason: String(args.reason || '刪除檔案'),
    });
    if (!approved) return { ok: false, rejected: true, error: '使用者拒絕刪除檔案' };
    fs.rmSync(targetPath, { recursive: true, force: false });
    return { ok: true, tier: 2, deleted: targetPath };
  }

  return { ok: false, error: `不支援的檔案動作：${action}` };
}

module.exports = {
  executeClipboard,
  executeFiles,
};
