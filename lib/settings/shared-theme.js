/**
 * Shared Obsidian Violet theme tokens and base dialog CSS for Electron sub-windows.
 * Public API: { SHARED_DIALOG_CSS }.
 * Invariant: Keep all --gp-* design tokens and reduced-motion rules intact.
 */
const SHARED_DIALOG_CSS = `
    :root {
      --gp-bg-canvas: #0f111a;
      --gp-bg-surface: #171a26;
      --gp-bg-elevated: #1e2336;
      --gp-bg-input: #0b0d14;
      --gp-border-subtle: #252b42;
      --gp-border-default: #323b5e;
      --gp-border-focus: #8f84ff;
      --gp-text-primary: #eef1f8;
      --gp-text-secondary: #b9c2d8;
      --gp-text-muted: #94a0bc;
      --gp-accent: #6c5ce7;
      --gp-accent-hover: #7c6ff7;
      --gp-accent-soft: rgba(124, 111, 247, 0.16);
      --gp-accent-text: #b7b0ff;
      --gp-success: #55efc4;
      --gp-warning: #ffd180;
      --gp-danger: #ff7675;
      --gp-info: #74b9ff;
      --gp-font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang TC", "Microsoft JhengHei", sans-serif;
      --gp-font-mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      --gp-fs-xs: 11.5px;
      --gp-fs-sm: 12.5px;
      --gp-fs-base: 14px;
      --gp-fs-md: 15px;
      --gp-fs-lg: 16.5px;
      --gp-sp-1: 4px;
      --gp-sp-2: 8px;
      --gp-sp-3: 12px;
      --gp-sp-4: 16px;
      --gp-r-sm: 8px;
      --gp-r-md: 12px;
      --gp-r-lg: 16px;
      --gp-r-pill: 999px;
      --gp-shadow-panel: 0 14px 36px rgba(0, 0, 0, 0.55);
      --gp-focus-ring: 0 0 0 2px #0f111a, 0 0 0 4px var(--gp-border-focus);
      --gp-ease: cubic-bezier(0.22, 1, 0.36, 1);
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    html, body {
      width: 100%;
      height: 100%;
      background: transparent;
      font-family: var(--gp-font-sans);
      font-size: var(--gp-fs-base);
      color: var(--gp-text-primary);
      overflow: hidden;
      user-select: none;
    }
    .card {
      width: 100%;
      height: 100%;
      background: linear-gradient(180deg, var(--gp-bg-surface) 0%, var(--gp-bg-canvas) 100%);
      border: 1px solid var(--gp-border-default);
      border-radius: var(--gp-r-lg);
      padding: 18px 20px;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      -webkit-app-region: drag;
      box-shadow: var(--gp-shadow-panel);
    }
    .no-drag { -webkit-app-region: no-drag; }
    h2 {
      font-size: var(--gp-fs-lg);
      font-weight: 700;
      color: var(--gp-text-primary);
    }
    .dialog-scroll {
      flex: 1;
      min-height: 0;
      overflow-y: auto;
      overscroll-behavior: contain;
      padding-right: var(--gp-sp-1);
      scrollbar-width: thin;
      scrollbar-color: var(--gp-border-default) transparent;
    }
    .dialog-scroll::-webkit-scrollbar { width: 6px; }
    .dialog-scroll::-webkit-scrollbar-track { background: transparent; }
    .dialog-scroll::-webkit-scrollbar-thumb { background: var(--gp-border-default); border-radius: var(--gp-r-pill); }
    .dialog-scroll::-webkit-scrollbar-thumb:hover { background: var(--gp-border-focus); }
    .btn, .btn-primary, .btn-secondary {
      border-radius: var(--gp-r-md);
      padding: var(--gp-sp-2) 14px;
      font-size: var(--gp-fs-sm);
      font-weight: 600;
      cursor: pointer;
      border: 1px solid var(--gp-border-default);
      background: var(--gp-bg-elevated);
      color: var(--gp-text-secondary);
      transition: background 0.16s var(--gp-ease), border-color 0.16s var(--gp-ease), color 0.16s var(--gp-ease);
    }
    .btn:hover, .btn-secondary:hover { border-color: var(--gp-accent); color: var(--gp-text-primary); }
    .btn.primary, .btn-primary {
      background: var(--gp-accent);
      border-color: var(--gp-accent);
      color: var(--gp-text-primary);
    }
    .btn.primary:hover, .btn-primary:hover {
      background: var(--gp-accent-hover);
      border-color: var(--gp-accent-hover);
    }
    .btn.danger {
      border-color: rgba(255, 118, 117, 0.42);
      background: rgba(255, 118, 117, 0.12);
      color: var(--gp-danger);
    }
    .btn.danger:hover {
      border-color: var(--gp-danger);
      background: rgba(255, 118, 117, 0.22);
      color: var(--gp-text-primary);
    }
    button:disabled { opacity: 0.45; cursor: not-allowed; }
    button:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible {
      outline: none;
      box-shadow: var(--gp-focus-ring);
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        transition: none !important;
        animation: none !important;
        scroll-behavior: auto !important;
      }
    }
`;

module.exports = { SHARED_DIALOG_CSS };
