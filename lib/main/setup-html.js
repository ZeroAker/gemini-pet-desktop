/**
 * Pure HTML/data-URL generator for the first-run Cloudflare Workers connection setup window.
 * Public API: { buildSetupHtml(currentUrl, hasSavedSecret) }.
 * Invariant: Reuses SHARED_DIALOG_CSS and submits via window.electronPet.saveServerUrl.
 */
const { SHARED_DIALOG_CSS } = require('../../settings-ui');

function buildSetupHtml(currentUrl = '', hasSavedSecret = false) {
  const displayUrl = currentUrl ? currentUrl.replace(/[?&]mode=desktop\b/i, '').replace(/\?$/, '') : '';
  const secretHint = hasSavedSecret ? '已儲存本機 Secret（留空保持不變）' : '請填入與 Cloudflare DESKTOP_IPC_SECRET 相同的密碼';
  const html = `<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <title>Gemini 桌寵連線設定</title>
  <style>
${SHARED_DIALOG_CSS}
    .card {
      padding: 20px;
      justify-content: space-between;
    }
    .header-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: var(--gp-sp-2);
    }
    .desc {
      font-size: var(--gp-fs-sm);
      color: var(--gp-text-muted);
      line-height: 1.5;
      margin-top: var(--gp-sp-2);
    }
    .field-wrap {
      margin-top: var(--gp-sp-3);
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    label {
      font-size: var(--gp-fs-sm);
      color: var(--gp-text-secondary);
      font-weight: 600;
    }
    input {
      width: 100%;
      background: var(--gp-bg-input);
      color: var(--gp-text-primary);
      border: 1px solid var(--gp-border-default);
      border-radius: var(--gp-r-md);
      padding: 10px var(--gp-sp-3);
      font-size: var(--gp-fs-base);
      transition: border-color 0.16s var(--gp-ease);
    }
    input:focus { border-color: var(--gp-border-focus); }
    .err {
      font-size: var(--gp-fs-xs);
      color: var(--gp-danger);
      min-height: 16px;
    }
    .actions {
      display: flex;
      justify-content: flex-end;
      gap: var(--gp-sp-2);
    }
  </style>
</head>
<body>
  <div class="card">
    <div class="header-row" style="flex-shrink:0;">
      <h2>🐱 Gemini 桌寵 · 首次連線設定</h2>
    </div>
    <div class="dialog-scroll no-drag" style="margin-top:var(--gp-sp-2);">
      <p class="desc" style="margin-top:0;">請輸入你的 Cloudflare Workers 部署網址。此設定僅儲存於你電腦本機的 AppData 目錄，不會寫入專案或上傳至 GitHub。</p>
      <div class="field-wrap">
        <label for="urlInput">Cloudflare Workers 網址</label>
        <input id="urlInput" type="url" placeholder="https://gemini-pet-bff.你的子網域.workers.dev" value="${displayUrl.replace(/"/g, '&quot;')}" autofocus />
      </div>
      <div class="field-wrap">
        <label for="secretInput">DESKTOP_IPC_SECRET（桌面端專屬驗證碼）</label>
        <input id="secretInput" type="password" placeholder="${secretHint.replace(/"/g, '&quot;')}" />
        <div class="err" id="errMsg" role="alert" aria-live="assertive"></div>
      </div>
    </div>
    <div class="actions no-drag" style="flex-shrink:0;padding-top:var(--gp-sp-2);">
      <button type="button" class="btn-secondary" id="quitBtn">結束</button>
      <button type="button" class="btn-primary" id="saveBtn">儲存並啟動桌寵</button>
    </div>
  </div>
  <script>
    const input = document.getElementById('urlInput');
    const secretInput = document.getElementById('secretInput');
    const errEl = document.getElementById('errMsg');
    const saveBtn = document.getElementById('saveBtn');
    const quitBtn = document.getElementById('quitBtn');
    const hasSavedSecret = ${hasSavedSecret ? 'true' : 'false'};

    async function submitUrl() {
      const val = input.value.trim();
      const secretVal = secretInput.value.trim();
      if (!val) {
        errEl.textContent = '請填入 Cloudflare Workers 網址';
        return;
      }
      if (!secretVal && !hasSavedSecret) {
        errEl.textContent = '請填入 DESKTOP_IPC_SECRET（需與 Cloudflare 設定相同）';
        return;
      }
      saveBtn.disabled = true;
      errEl.textContent = '';
      try {
        await window.electronPet.saveServerUrl({ url: val, desktopSecret: secretVal });
      } catch (e) {
        errEl.textContent = (e && e.message) ? e.message : '設定格式無效，請重新確認';
        saveBtn.disabled = false;
      }
    }

    saveBtn.onclick = submitUrl;
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') submitUrl();
    });
    secretInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') submitUrl();
    });
    quitBtn.onclick = () => window.close();
  </script>
</body>
</html>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

module.exports = { buildSetupHtml };
