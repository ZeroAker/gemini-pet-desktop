const { clipboard, dialog, screen, shell } = require('electron');
const { execFile } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const SAFE_TIER1_HOTKEYS = new Set([
  'escape',
  'esc',
  'pageup',
  'pagedown',
  'home',
  'end',
  'up',
  'down',
  'left',
  'right',
  'tab',
  'ctrl+c',
  'ctrl+a',
  'ctrl+f',
]);

const SENSITIVE_GUI_PROCESSES = new Set([
  'powershell',
  'pwsh',
  'cmd',
  'windowsterminal',
  'wt',
  'regedit',
  'taskmgr',
  'mmc',
]);

const PRIVACY_GUI_KEYWORDS = [
  '1password',
  'bitwarden',
  'keepass',
  'lastpass',
  '無痕',
  'inprivate',
  'incognito',
  '銀行',
  'ebanking',
  '.env',
];

function getDefaultWorkspaceDir(documentsDir) {
  const baseDocs = documentsDir || path.join(os.homedir(), 'Documents');
  return path.join(baseDocs, 'GeminiPetWorkspace');
}

function sanitizeActionsConfig(raw, documentsDir) {
  const src = raw && typeof raw === 'object' ? raw : {};
  const defaultWs = getDefaultWorkspaceDir(documentsDir);
  let workspaceDir = typeof src.workspaceDir === 'string' && src.workspaceDir.trim()
    ? path.resolve(src.workspaceDir.trim())
    : defaultWs;

  if (!path.isAbsolute(workspaceDir)) {
    workspaceDir = defaultWs;
  }

  return {
    enabled: Boolean(src.enabled),
    guiEnabled: Boolean(src.guiEnabled),
    workspaceDir,
  };
}

function isPathInside(targetPath, parentDir) {
  const rel = path.relative(path.resolve(parentDir), path.resolve(targetPath));
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
}

function isHardBlockedPath(targetPath, userDataDir) {
  const normalized = path.resolve(targetPath).toLowerCase();
  const baseName = path.basename(normalized);
  if (baseName === '.env' || baseName.startsWith('.env.')) {
    return '禁止存取 .env 環境變數敏感檔案';
  }
  if (userDataDir && isPathInside(normalized, userDataDir)) {
    return '禁止存取桌寵核心設定與 WhatsApp 憑證目錄';
  }
  const home = os.homedir().toLowerCase();
  const blockedPrefixes = [
    path.join(home, '.ssh'),
    path.join(home, '.gnupg'),
    path.join(home, '.aws'),
    path.join(home, 'appdata'),
    'c:\\windows',
    'c:\\program files',
    'c:\\program files (x86)',
  ];
  for (const prefix of blockedPrefixes) {
    if (normalized === prefix || normalized.startsWith(`${prefix}\\`)) {
      return `禁止存取系統或憑證保護目錄 (${prefix})`;
    }
  }
  return null;
}

function resolveSafePath(rawPath, workspaceDir) {
  const input = String(rawPath || '').trim();
  if (!input || input === '.' || input.toLowerCase() === 'workspace') {
    return path.resolve(workspaceDir);
  }
  const home = os.homedir();
  const aliasMap = [
    ['workspace/', workspaceDir],
    ['workspace\\', workspaceDir],
    ['desktop/', path.join(home, 'Desktop')],
    ['desktop\\', path.join(home, 'Desktop')],
    ['downloads/', path.join(home, 'Downloads')],
    ['downloads\\', path.join(home, 'Downloads')],
    ['documents/', path.join(home, 'Documents')],
    ['documents\\', path.join(home, 'Documents')],
    ['~/', home],
    ['~\\', home],
  ];
  const lower = input.toLowerCase();
  for (const [prefix, base] of aliasMap) {
    if (lower === prefix.slice(0, -1)) {
      return path.resolve(base);
    }
    if (lower.startsWith(prefix)) {
      return path.resolve(base, input.slice(prefix.length));
    }
  }
  if (path.isAbsolute(input)) {
    return path.resolve(input);
  }
  return path.resolve(workspaceDir, input);
}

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

  async function executeFiles(args, cfg) {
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

  async function executeAppControl(args, cfg) {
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

  async function executePowerShellTool(args, cfg) {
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

  async function getActiveGuiWindowInfo(cfg) {
    const ps = [
      '$code = @"',
      'using System; using System.Text; using System.Runtime.InteropServices;',
      'public class GuiFocus {',
      '  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();',
      '  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int c);',
      '  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);',
      '}',
      '"@',
      'Add-Type -TypeDefinition $code -ErrorAction SilentlyContinue',
      '$h = [GuiFocus]::GetForegroundWindow()',
      '$sb = New-Object System.Text.StringBuilder 512',
      '[void][GuiFocus]::GetWindowText($h, $sb, $sb.Capacity)',
      '$pidOut = 0; [void][GuiFocus]::GetWindowThreadProcessId($h, [ref]$pidOut)',
      '$proc = ""; if ($pidOut -gt 0) { $p = Get-Process -Id $pidOut -ErrorAction SilentlyContinue; if ($p) { $proc = $p.ProcessName } }',
      '[PSCustomObject]@{ title = $sb.ToString(); processName = $proc } | ConvertTo-Json -Compress',
    ].join('; ');
    const res = await runPowerShell(ps, cfg.workspaceDir, 2000);
    if (!res.ok || !res.stdout) return { title: '', processName: '' };
    try {
      const parsed = JSON.parse(res.stdout);
      return {
        title: typeof parsed.title === 'string' ? parsed.title : '',
        processName: typeof parsed.processName === 'string' ? parsed.processName : '',
      };
    } catch {
      return { title: '', processName: '' };
    }
  }

  function normToScreenPoint(rawX, rawY) {
    const nx = Math.max(0, Math.min(1000, Number(rawX) || 0));
    const ny = Math.max(0, Math.min(1000, Number(rawY) || 0));
    const mainWin = getMainWindow();
    let targetDisplay = screen.getPrimaryDisplay();
    try {
      const capturedDisplay =
        lastGuiDisplayId !== null
          ? screen.getAllDisplays().find((d) => String(d.id) === String(lastGuiDisplayId))
          : null;
      if (capturedDisplay) {
        targetDisplay = capturedDisplay;
      } else if (mainWin && !mainWin.isDestroyed()) {
        targetDisplay = screen.getDisplayMatching(mainWin.getBounds()) || targetDisplay;
      }
    } catch {
      // fallback primary display
    }
    const bounds = targetDisplay.bounds;
    const rawDipX = Math.round(bounds.x + (nx / 1000) * bounds.width);
    const rawDipY = Math.round(bounds.y + (ny / 1000) * bounds.height);
    const dipX = Math.max(bounds.x, Math.min(bounds.x + bounds.width - 1, rawDipX));
    const dipY = Math.max(bounds.y, Math.min(bounds.y + bounds.height - 1, rawDipY));
    const screenPt = screen.dipToScreenPoint({ x: dipX, y: dipY });
    return {
      normX: Math.round(nx),
      normY: Math.round(ny),
      dipX,
      dipY,
      screenX: screenPt.x,
      screenY: screenPt.y,
      displayId: targetDisplay.id,
      scaleFactor: targetDisplay.scaleFactor || 1,
    };
  }

  function mapKeyNameToVk(keyToken) {
    const k = String(keyToken || '').trim().toLowerCase();
    const map = {
      ctrl: 0x11,
      control: 0x11,
      shift: 0x10,
      alt: 0x12,
      win: 0x5b,
      meta: 0x5b,
      enter: 0x0d,
      return: 0x0d,
      tab: 0x09,
      escape: 0x1b,
      esc: 0x1b,
      space: 0x20,
      backspace: 0x08,
      delete: 0x2e,
      del: 0x2e,
      home: 0x24,
      end: 0x23,
      pageup: 0x21,
      pagedown: 0x22,
      left: 0x25,
      up: 0x26,
      right: 0x27,
      down: 0x28,
      f1: 0x70, f2: 0x71, f3: 0x72, f4: 0x73, f5: 0x74, f6: 0x75,
      f7: 0x76, f8: 0x77, f9: 0x78, f10: 0x79, f11: 0x7a, f12: 0x7b,
    };
    if (map[k]) return map[k];
    if (/^[a-z0-9]$/.test(k)) {
      return k.toUpperCase().charCodeAt(0);
    }
    return null;
  }

  async function runWin32MouseAction(screenX, screenY, mouseAction, deltaY, cfg) {
    const x = Math.round(screenX);
    const y = Math.round(screenY);
    const ops = [
      'try { [void]$t::SetProcessDpiAwarenessContext([IntPtr](-4)) } catch { try { [void]$t::SetProcessDPIAware() } catch {} }',
      `[void]$t::SetCursorPos(${x}, ${y})`,
      `[void]$t::SetCursorPos(${x}, ${y})`,
    ];
    if (mouseAction === 'click') {
      ops.push('Start-Sleep -Milliseconds 40', '$t::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero)', '$t::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero)');
    } else if (mouseAction === 'double_click') {
      ops.push(
        'Start-Sleep -Milliseconds 40',
        '$t::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero)',
        '$t::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero)',
        'Start-Sleep -Milliseconds 60',
        '$t::mouse_event(0x0002, 0, 0, 0, [UIntPtr]::Zero)',
        '$t::mouse_event(0x0004, 0, 0, 0, [UIntPtr]::Zero)'
      );
    } else if (mouseAction === 'right_click') {
      ops.push('Start-Sleep -Milliseconds 40', '$t::mouse_event(0x0008, 0, 0, 0, [UIntPtr]::Zero)', '$t::mouse_event(0x0010, 0, 0, 0, [UIntPtr]::Zero)');
    } else if (mouseAction === 'scroll') {
      const wheel = Math.round((Number(deltaY) || -3) * 120);
      ops.push(`$t::mouse_event(0x0800, 0, 0, ${wheel}, [UIntPtr]::Zero)`);
    }
    const ps = [
      "$code = '[DllImport(\"user32.dll\")] public static extern bool SetProcessDpiAwarenessContext(IntPtr dpiContext); [DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware(); [DllImport(\"user32.dll\")] public static extern bool SetCursorPos(int X, int Y); [DllImport(\"user32.dll\")] public static extern void mouse_event(uint dwFlags, uint dx, uint dy, int dwData, UIntPtr dwExtraInfo);'",
      '$t = Add-Type -MemberDefinition $code -Name WinMouse -Namespace Win32 -PassThru',
      ...ops,
    ].join('; ');
    return runPowerShell(ps, cfg.workspaceDir, 4000);
  }

  async function sendWin32Hotkey(vkCodes, cfg) {
    const downOps = vkCodes.map((vk) => `$t::keybd_event(${vk}, 0, 0, [UIntPtr]::Zero)`);
    const upOps = [...vkCodes].reverse().map((vk) => `$t::keybd_event(${vk}, 0, 2, [UIntPtr]::Zero)`);
    const ps = [
      "$code = '[DllImport(\"user32.dll\")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);'",
      '$t = Add-Type -MemberDefinition $code -Name WinKey -Namespace Win32 -PassThru',
      ...downOps,
      'Start-Sleep -Milliseconds 35',
      ...upOps,
    ].join('; ');
    return runPowerShell(ps, cfg.workspaceDir, 4000);
  }

  async function executeGuiAction(args, cfg) {
    if (!cfg.guiEnabled) {
      return { ok: false, disabled: true, error: '使用者尚未在設定開啟「允許 GUI 鍵鼠操控」' };
    }

    const action = String(args.action || '').toLowerCase();
    const winInfo = await getActiveGuiWindowInfo(cfg);
    const haystack = `${winInfo.title} ${winInfo.processName}`.toLowerCase();
    for (const kw of PRIVACY_GUI_KEYWORDS) {
      if (kw && haystack.includes(kw)) {
        return { ok: false, blocked: true, error: `目前前景視窗屬於隱私保護範圍 (${kw})，禁止 GUI 操作` };
      }
    }

    const isSensitiveWin = SENSITIVE_GUI_PROCESSES.has((winInfo.processName || '').toLowerCase());
    const sensitiveWarning = isSensitiveWin
      ? `⚠️ 警告：目前前景視窗為系統／終端機程式 (${winInfo.processName})！\n`
      : '';
    const windowLabel = [winInfo.processName, winInfo.title].filter(Boolean).join(' - ') || '未知視窗';

    if (action === 'move' || action === 'scroll') {
      const pt = normToScreenPoint(args.x, args.y);
      const res = await runWin32MouseAction(pt.screenX, pt.screenY, action, args.delta_y, cfg);
      return { ...res, tier: 1, action, point: pt };
    }

    if (action === 'click' || action === 'double_click' || action === 'right_click') {
      const pt = normToScreenPoint(args.x, args.y);
      // 先移動游標至目標座標，方便使用者肉眼核對點擊位置
      await runWin32MouseAction(pt.screenX, pt.screenY, 'move', 0, cfg);
      const approved = await confirmTier2Action({
        tool: 'pc_gui_action',
        actionLabel: `滑鼠操作 (${action})`,
        detail: `${sensitiveWarning}前景視窗：${windowLabel}\n目標正規化座標：(${pt.normX}, ${pt.normY}) -> 螢幕像素 (${pt.screenX}, ${pt.screenY})`,
        reason: String(args.reason || '點擊畫面目標位置'),
      });
      if (!approved) return { ok: false, rejected: true, error: '使用者拒絕滑鼠點擊操作' };
      const res = await runWin32MouseAction(pt.screenX, pt.screenY, action, 0, cfg);
      return { ...res, tier: 2, action, point: pt };
    }

    if (action === 'type_text') {
      const text = String(args.text ?? '').slice(0, 1000);
      if (!text) return { ok: false, error: 'type_text 內容不可為空' };
      const approved = await confirmTier2Action({
        tool: 'pc_gui_action',
        actionLabel: '鍵盤輸入文字',
        detail: `${sensitiveWarning}前景視窗：${windowLabel}\n輸入內容：\n${text}`,
        reason: String(args.reason || '於目前焦點輸入文字'),
      });
      if (!approved) return { ok: false, rejected: true, error: '使用者拒絕輸入文字' };

      const prevClip = clipboard.readText();
      clipboard.writeText(text);
      const pasteRes = await sendWin32Hotkey([0x11, 0x56], cfg);
      setTimeout(() => {
        try {
          clipboard.writeText(prevClip);
        } catch {
          // ignore restore error
        }
      }, 150);
      return { ...pasteRes, tier: 2, action, typed_length: text.length };
    }

    if (action === 'hotkey') {
      const rawKeys = String(args.keys || '').trim().toLowerCase();
      if (!rawKeys) return { ok: false, error: '請指定快捷鍵 keys（如 ctrl+c 或 enter）' };
      const tokens = rawKeys.split('+').map((t) => t.trim()).filter(Boolean);
      const vkCodes = tokens.map(mapKeyNameToVk);
      if (vkCodes.some((vk) => vk === null) || vkCodes.length === 0) {
        return { ok: false, error: `包含不支援的按鍵名稱：${rawKeys}` };
      }

      const normalizedCombo = tokens.join('+');
      const isTier1Safe = !isSensitiveWin && SAFE_TIER1_HOTKEYS.has(normalizedCombo);
      if (!isTier1Safe) {
        const approved = await confirmTier2Action({
          tool: 'pc_gui_action',
          actionLabel: `發送快捷鍵 (${normalizedCombo})`,
          detail: `${sensitiveWarning}前景視窗：${windowLabel}\n按鍵組合：${normalizedCombo}`,
          reason: String(args.reason || '執行鍵盤快捷鍵'),
        });
        if (!approved) return { ok: false, rejected: true, error: '使用者拒絕快捷鍵操作' };
      }
      const res = await sendWin32Hotkey(vkCodes, cfg);
      return { ...res, tier: isTier1Safe ? 1 : 2, action, keys: normalizedCombo };
    }

    return { ok: false, error: `不支援的 GUI 動作：${action}` };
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
        result = await executeFiles(args, cfg);
      } else if (tool === 'pc_app_control') {
        result = await executeAppControl(args, cfg);
      } else if (tool === 'pc_run_powershell') {
        result = await executePowerShellTool(args, cfg);
      } else if (tool === 'pc_gui_action') {
        result = await executeGuiAction(args, cfg);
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
