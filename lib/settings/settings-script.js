/**
 * Inline client-side controller script generator for the display settings window.
 * Public API: { buildSettingsScript(initialSettings, defaults) }.
 * Invariant: Controls avatarScale, bubbleScale, gazeTrackingMode/gazeRadius, outfitMode/xmasMustache via window.electronPet.
 */
function buildSettingsScript(initialSettings, defaults) {
  const safeInit = JSON.stringify(initialSettings);
  const safeDefaults = JSON.stringify(defaults);

  return `    const DEFAULTS = ${safeDefaults};
    let current = ${safeInit};

    const avatarRange = document.getElementById('avatarRange');
    const avatarVal = document.getElementById('avatarVal');
    const avatarPresetBtns = Array.from(document.querySelectorAll('#avatarPresets .preset-btn'));

    const bubbleRange = document.getElementById('bubbleRange');
    const bubbleVal = document.getElementById('bubbleVal');
    const bubblePresetBtns = Array.from(document.querySelectorAll('#bubblePresets .preset-btn'));

    const gazeVal = document.getElementById('gazeVal');
    const gazePresetBtns = Array.from(document.querySelectorAll('#gazePresets .preset-btn'));
    const gazeRadiusBox = document.getElementById('gazeRadiusBox');
    const gazeRadiusRange = document.getElementById('gazeRadiusRange');
    const gazeRadiusVal = document.getElementById('gazeRadiusVal');
    const GAZE_LABELS = { global: '全局追蹤', hover: '靠近本體', off: '已關閉' };

    const outfitVal = document.getElementById('outfitVal');
    const outfitPresetBtns = Array.from(document.querySelectorAll('#outfitPresets .preset-btn[data-outfit]'));
    const mustacheToggleBtn = document.getElementById('mustacheToggleBtn');

    const statusMsg = document.getElementById('statusMsg');
    const resetBtn = document.getElementById('resetBtn');
    const doneBtn = document.getElementById('doneBtn');
    const closeTopBtn = document.getElementById('closeTopBtn');

    let statusTimer = null;
    function flashStatus(text) {
      statusMsg.textContent = text;
      if (statusTimer) clearTimeout(statusTimer);
      statusTimer = setTimeout(() => { statusMsg.textContent = ''; }, 1800);
    }

    function syncControl(rangeEl, badgeEl, buttons, val) {
      const num = Number(val);
      const pctText = Math.round(num * 100) + '%';
      rangeEl.value = String(num);
      rangeEl.setAttribute('aria-valuetext', pctText);
      badgeEl.textContent = pctText;
      buttons.forEach((btn) => {
        const bVal = Number(btn.getAttribute('data-val'));
        btn.classList.toggle('active', Math.abs(bVal - num) < 0.001);
      });
    }

    function render() {
      syncControl(avatarRange, avatarVal, avatarPresetBtns, current.avatarScale);
      syncControl(bubbleRange, bubbleVal, bubblePresetBtns, current.bubbleScale);
      const mode = (current.gazeTrackingMode === 'hover' || current.gazeTrackingMode === 'off')
        ? current.gazeTrackingMode
        : 'global';
      const radius = Number.isFinite(Number(current.gazeRadius)) ? Math.round(Number(current.gazeRadius)) : (DEFAULTS.gazeRadius || 220);
      gazeVal.textContent = GAZE_LABELS[mode] || '全局追蹤';
      gazePresetBtns.forEach((btn) => {
        btn.classList.toggle('active', btn.getAttribute('data-gaze') === mode);
      });
      gazeRadiusRange.value = String(radius);
      gazeRadiusRange.setAttribute('aria-valuetext', radius + 'px');
      gazeRadiusVal.textContent = radius + 'px';
      gazeRadiusBox.style.opacity = mode === 'hover' ? '1' : '0.45';
      gazeRadiusRange.disabled = mode !== 'hover';

      const outfit = current.outfitMode === 'xmas' ? 'xmas' : 'default';
      const mustacheOn = typeof current.xmasMustache === 'boolean' ? current.xmasMustache : true;
      outfitVal.textContent = outfit === 'xmas' ? (mustacheOn ? '聖誕裝＋鬍鬚' : '聖誕裝') : '原裝';
      outfitPresetBtns.forEach((btn) => {
        btn.classList.toggle('active', btn.getAttribute('data-outfit') === outfit);
      });
      mustacheToggleBtn.classList.toggle('active', outfit === 'xmas' && mustacheOn);
      mustacheToggleBtn.disabled = outfit !== 'xmas';
      mustacheToggleBtn.style.opacity = outfit === 'xmas' ? '1' : '0.45';
    }

    let saveTimer = null;
    let hasPendingSave = false;
    function cancelPendingSave() {
      if (saveTimer) {
        clearTimeout(saveTimer);
        saveTimer = null;
      }
      hasPendingSave = false;
    }
    function flushPendingSave() {
      if (saveTimer) {
        clearTimeout(saveTimer);
        saveTimer = null;
      }
      if (!hasPendingSave) return;
      hasPendingSave = false;
      window.electronPet.saveSettings({ ...current });
    }
    function scheduleSave() {
      if (saveTimer) clearTimeout(saveTimer);
      hasPendingSave = true;
      saveTimer = setTimeout(() => {
        saveTimer = null;
        flushPendingSave();
      }, 100);
    }

    function closeSettingsWindow() {
      flushPendingSave();
      window.close();
    }

    async function persist(next, msg) {
      cancelPendingSave();
      current = await window.electronPet.saveSettings(next);
      render();
      if (msg) flashStatus(msg);
    }

    avatarRange.addEventListener('input', () => {
      current.avatarScale = Number(avatarRange.value);
      render();
      scheduleSave();
    });
    avatarRange.addEventListener('change', flushPendingSave);

    bubbleRange.addEventListener('input', () => {
      current.bubbleScale = Number(bubbleRange.value);
      render();
      scheduleSave();
    });
    bubbleRange.addEventListener('change', flushPendingSave);

    avatarPresetBtns.forEach((btn) => {
      btn.onclick = () => {
        current.avatarScale = Number(btn.getAttribute('data-val'));
        persist(current, '已套用 Avatar 比例');
      };
    });

    bubblePresetBtns.forEach((btn) => {
      btn.onclick = () => {
        current.bubbleScale = Number(btn.getAttribute('data-val'));
        persist(current, '已套用對話泡泡比例');
      };
    });

    gazePresetBtns.forEach((btn) => {
      btn.onclick = () => {
        const mode = btn.getAttribute('data-gaze') || 'global';
        current.gazeTrackingMode = mode;
        persist(current, '已套用視線追蹤：' + (GAZE_LABELS[mode] || '全局追蹤'));
      };
    });

    gazeRadiusRange.addEventListener('input', () => {
      current.gazeRadius = Number(gazeRadiusRange.value);
      render();
      scheduleSave();
    });
    gazeRadiusRange.addEventListener('change', flushPendingSave);

    outfitPresetBtns.forEach((btn) => {
      btn.onclick = () => {
        const nextOutfit = btn.getAttribute('data-outfit') === 'xmas' ? 'xmas' : 'default';
        current.outfitMode = nextOutfit;
        persist(current, nextOutfit === 'xmas' ? '已換上聖誕服飾 🎄' : '已換回原裝 ✨');
      };
    });

    mustacheToggleBtn.onclick = () => {
      if (current.outfitMode !== 'xmas') return;
      const curMustache = typeof current.xmasMustache === 'boolean' ? current.xmasMustache : true;
      current.xmasMustache = !curMustache;
      persist(current, current.xmasMustache ? '已戴上白色鬍鬚 🎅' : '已除下白色鬍鬚');
    };

    resetBtn.onclick = async () => {
      cancelPendingSave();
      current = await window.electronPet.resetSettings();
      render();
      flashStatus('已重設為預設設定');
    };

    doneBtn.onclick = closeSettingsWindow;
    closeTopBtn.onclick = closeSettingsWindow;
    window.addEventListener('beforeunload', flushPendingSave);
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeSettingsWindow();
    });

    render();`;
}

module.exports = { buildSettingsScript };
