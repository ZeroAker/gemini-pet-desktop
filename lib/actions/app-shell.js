/**
 * Subprocess PowerShell runner plus app-control and shell action executors.
 * Public API: { runPowerShell, executeAppControl, executePowerShellTool }.
 * Invariant: Blocks credential/config access in PowerShell and requires Tier 2 confirmation for app launches and shell commands.
 */
const { shell } = require('electron');
const { execFile } = require('node:child_process');
const fs = require('node:fs');
const { isHardBlockedPath, resolveSafePath } = require('./policy');

function runPowerShell(command, cwd, timeoutMs = 20000) {
  return new Promise((resolve) => {
    const opts = {
      timeout: timeoutMs,
      windowsHide: true,
      maxBuffer: 512 * 1024,
    };
    if (cwd && fs.existsSync(cwd)) {
      opts.cwd = cwd;
    }
    const encodedCommand = Buffer.from(String(command || ''), 'utf16le').toString('base64');
    execFile(
      'powershell.exe',
      ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', encodedCommand],
      opts,
      (err, stdout, stderr) => {
        const outStr = String(stdout || '').trim().slice(0, 2000);
        const errStr = String(stderr || '').trim().slice(0, 1200);
        if (err) {
          resolve({
            ok: false,
            timed_out: Boolean(err.killed),
            code: typeof err.code === 'number' ? err.code : 1,
            stdout: outStr,
            stderr: errStr || err.message,
          });
          return;
        }
        resolve({
          ok: true,
          code: 0,
          stdout: outStr,
          stderr: errStr,
        });
      }
    );
  });
}

async function executeAppControl(args, cfg, { confirmTier2Action }) {
  const action = String(args.action || '').toLowerCase();
  const target = String(args.target || '').trim();

  if (action === 'list_windows') {
    const ps = 'Get-Process | Where-Object { $_.MainWindowTitle -ne "" } | Select-Object -First 30 ProcessName, MainWindowTitle | ConvertTo-Json -Compress';
    const res = await runPowerShell(ps, cfg.workspaceDir, 5000);
    if (!res.ok) return res;
    try {
      const parsed = res.stdout ? JSON.parse(res.stdout) : [];
      const list = Array.isArray(parsed) ? parsed : [parsed];
      return { ok: true, tier: 0, windows: list };
    } catch {
      return { ok: true, tier: 0, raw: res.stdout };
    }
  }

  if (action === 'open_url') {
    try {
      const parsed = new URL(target);
      if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
        return { ok: false, error: '僅允許開啟 http:// 或 https:// 網址' };
      }
      await shell.openExternal(parsed.toString());
      return { ok: true, tier: 1, opened_url: parsed.toString() };
    } catch {
      return { ok: false, error: '網址格式無效' };
    }
  }

  if (action === 'media_key') {
    const vkMap = {
      play_pause: '0xB3',
      next: '0xB0',
      prev: '0xB1',
      mute: '0xAD',
      vol_up: '0xAF',
      vol_down: '0xAE',
    };
    const vk = vkMap[target.toLowerCase()];
    if (!vk) {
      return { ok: false, error: 'media_key 僅支援 play_pause | next | prev | mute | vol_up | vol_down' };
    }
    const ps = [
      "$code = '[DllImport(\"user32.dll\")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);'",
      '$t = Add-Type -MemberDefinition $code -Name MediaKey -Namespace Win32 -PassThru',
      `$t::keybd_event(${vk}, 0, 0, [UIntPtr]::Zero)`,
      `$t::keybd_event(${vk}, 0, 2, [UIntPtr]::Zero)`,
    ].join('; ');
    const res = await runPowerShell(ps, cfg.workspaceDir, 4000);
    return { ...res, tier: 1, key: target };
  }

  if (action === 'focus_window') {
    if (!target) return { ok: false, error: '請提供視窗名稱或進程關鍵字' };
    const safeNeedle = target.replace(/'/g, "''");
    const ps = [
      `$p = Get-Process | Where-Object { $_.MainWindowTitle -like '*${safeNeedle}*' -or $_.ProcessName -like '*${safeNeedle}*' } | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1`,
      'if (-not $p) { Write-Output "NOT_FOUND"; exit 1 }',
      "$code = '[DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr hWnd); [DllImport(\"user32.dll\")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);'",
      '$t = Add-Type -MemberDefinition $code -Name WinFocusCtrl -Namespace Win32 -PassThru',
      '[void]$t::ShowWindow($p.MainWindowHandle, 9)',
      '[void]$t::SetForegroundWindow($p.MainWindowHandle)',
      'Write-Output $p.MainWindowTitle',
    ].join('; ');
    const res = await runPowerShell(ps, cfg.workspaceDir, 4000);
    return { ...res, tier: 1 };
  }

  if (action === 'open_path' || action === 'launch_app') {
    if (!target) return { ok: false, error: '請提供要開啟的程式名稱或檔案路徑' };
    const approved = await confirmTier2Action({
      tool: 'pc_app_control',
      actionLabel: '開啟本機程式或檔案',
      detail: target,
      reason: String(args.reason || '啟動指定應用程式或開啟檔案'),
    });
    if (!approved) return { ok: false, rejected: true, error: '使用者拒絕開啟程式／檔案' };

    if (fs.existsSync(target) || /^[a-zA-Z]:[\\/]/.test(target)) {
      const errMsg = await shell.openPath(target);
      if (errMsg) return { ok: false, error: errMsg };
      return { ok: true, tier: 2, opened: target };
    }

    const safeTarget = target.replace(/'/g, "''");
    const res = await runPowerShell(`Start-Process -FilePath '${safeTarget}'`, cfg.workspaceDir, 6000);
    return { ...res, tier: 2, launched: target };
  }

  return { ok: false, error: `不支援的應用程式控制動作：${action}` };
}

async function executePowerShellTool(args, cfg, { userDataDir, confirmTier2Action }) {
  const command = String(args.command || '').trim();
  if (!command) return { ok: false, error: 'PowerShell 指令不可為空' };
  if (/wa-auth|pet-desktop-config\.json/i.test(command)) {
    return { ok: false, blocked: true, error: '禁止指令存取桌寵憑證或設定檔' };
  }
  const cwd = args.cwd ? resolveSafePath(args.cwd, cfg.workspaceDir) : cfg.workspaceDir;
  const blocked = isHardBlockedPath(cwd, userDataDir);
  if (blocked) return { ok: false, blocked: true, error: blocked };

  const approved = await confirmTier2Action({
    tool: 'pc_run_powershell',
    actionLabel: '執行 PowerShell 指令',
    detail: `${command}\n\n工作目錄：${cwd}`,
    reason: String(args.reason || '執行複雜系統任務'),
  });
  if (!approved) {
    return { ok: false, rejected: true, error: '使用者拒絕執行 PowerShell 指令' };
  }

  if (!fs.existsSync(cfg.workspaceDir)) {
    fs.mkdirSync(cfg.workspaceDir, { recursive: true });
  }
  const res = await runPowerShell(command, cwd, 20000);
  return { ...res, tier: 2, cwd };
}

module.exports = {
  runPowerShell,
  executeAppControl,
  executePowerShellTool,
};
