/**
 * Win32 GUI mouse, keyboard, and hotkey action executor with privacy/sensitive-window checks.
 * Public API: { executeGuiAction }.
 * Invariant: Requires cfg.guiEnabled, blocks PRIVACY_GUI_KEYWORDS windows, and gates clicks/typing/non-Tier1 hotkeys behind Tier 2 confirmation.
 */
const { clipboard, screen } = require('electron');
const { runPowerShell } = require('./app-shell');
const {
  PRIVACY_GUI_KEYWORDS,
  SAFE_TIER1_HOTKEYS,
  SENSITIVE_GUI_PROCESSES,
  mapKeyNameToVk,
} = require('./policy');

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

function normToScreenPoint(rawX, rawY, getMainWindow, lastGuiDisplayId) {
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

async function executeGuiAction(args, cfg, { getMainWindow, getLastGuiDisplayId, confirmTier2Action }) {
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
  const lastGuiDisplayId = getLastGuiDisplayId();

  if (action === 'move' || action === 'scroll') {
    const pt = normToScreenPoint(args.x, args.y, getMainWindow, lastGuiDisplayId);
    const res = await runWin32MouseAction(pt.screenX, pt.screenY, action, args.delta_y, cfg);
    return { ...res, tier: 1, action, point: pt };
  }

  if (action === 'click' || action === 'double_click' || action === 'right_click') {
    const pt = normToScreenPoint(args.x, args.y, getMainWindow, lastGuiDisplayId);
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

module.exports = { executeGuiAction };
