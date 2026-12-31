/**
 * Fallback foreground-window detector (PowerShell Win32) and Electron desktopCapturer screenshot helper.
 * Public API: { getForegroundWindowInfo, captureCompressedScreen }.
 * Invariant: Used when GPU Vision Sidecar is unavailable or forceImage GUI display coordinates are needed.
 */
const { desktopCapturer, screen } = require('electron');
const { execFile } = require('node:child_process');

function getForegroundWindowInfo() {
  if (process.platform !== 'win32') {
    return Promise.resolve({ title: '', processName: '', exePath: '' });
  }
  const psScript = [
    '$code = @"',
    'using System;',
    'using System.Text;',
    'using System.Runtime.InteropServices;',
    'public class WinFocus {',
    '  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();',
    '  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);',
    '  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);',
    '}',
    '"@',
    'Add-Type -TypeDefinition $code -ErrorAction SilentlyContinue',
    '$h = [WinFocus]::GetForegroundWindow()',
    '$sb = New-Object System.Text.StringBuilder 512',
    '[void][WinFocus]::GetWindowText($h, $sb, $sb.Capacity)',
    '$pidOut = 0',
    '[void][WinFocus]::GetWindowThreadProcessId($h, [ref]$pidOut)',
    '$procName = ""; $exePath = ""',
    'if ($pidOut -gt 0) { $p = Get-Process -Id $pidOut -ErrorAction SilentlyContinue; if ($p) { $procName = $p.ProcessName; try { if ($p.Path) { $exePath = [string]$p.Path } } catch {} } }',
    '[PSCustomObject]@{ title = $sb.ToString(); processName = $procName; exePath = $exePath } | ConvertTo-Json -Compress',
  ].join('; ');

  return new Promise((resolve) => {
    execFile(
      'powershell.exe',
      ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', psScript],
      { timeout: 1500, windowsHide: true, maxBuffer: 64 * 1024 },
      (err, stdout) => {
        if (err || !stdout) {
          resolve({ title: '', processName: '', exePath: '' });
          return;
        }
        try {
          const parsed = JSON.parse(String(stdout).trim());
          resolve({
            title: typeof parsed.title === 'string' ? parsed.title : '',
            processName: typeof parsed.processName === 'string' ? parsed.processName : '',
            exePath: typeof parsed.exePath === 'string' ? parsed.exePath : '',
          });
        } catch {
          resolve({ title: '', processName: '', exePath: '' });
        }
      }
    );
  });
}

async function captureCompressedScreen(mainWin) {
  let targetDisplay = screen.getPrimaryDisplay();
  try {
    if (mainWin && !mainWin.isDestroyed()) {
      targetDisplay = screen.getDisplayMatching(mainWin.getBounds()) || targetDisplay;
    } else {
      const pt = screen.getCursorScreenPoint();
      targetDisplay = screen.getDisplayNearestPoint(pt) || targetDisplay;
    }
  } catch {
    // fallback to primary display
  }

  const bounds = targetDisplay.size || { width: 1920, height: 1080 };
  const targetWidth = Math.min(1280, Math.max(640, bounds.width));
  const targetHeight = Math.max(360, Math.round((targetWidth * bounds.height) / Math.max(1, bounds.width)));

  const sources = await desktopCapturer.getSources({
    types: ['screen'],
    thumbnailSize: { width: targetWidth, height: targetHeight },
  });

  if (!sources || sources.length === 0) {
    throw new Error('無法擷取螢幕畫面，請確認桌面環境權限');
  }

  const matched = sources.find((s) => String(s.display_id) === String(targetDisplay.id)) || sources[0];
  const actualDisplay =
    screen.getAllDisplays().find((d) => String(d.id) === String(matched.display_id)) || targetDisplay;
  const thumbSize = matched.thumbnail.getSize();
  const jpegBuffer = matched.thumbnail.toJPEG(80);
  return {
    base64: jpegBuffer.toString('base64'),
    mime: 'image/jpeg',
    width: thumbSize.width || targetWidth,
    height: thumbSize.height || targetHeight,
    display: {
      id: actualDisplay.id,
      bounds: actualDisplay.bounds,
      size: actualDisplay.size,
      scaleFactor: actualDisplay.scaleFactor || 1,
    },
  };
}

module.exports = {
  getForegroundWindowInfo,
  captureCompressedScreen,
};
