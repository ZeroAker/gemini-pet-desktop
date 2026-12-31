/**
 * Core DOM references, shared mutable state, escaping, toast, modal stack, and tab navigation.
 * Load order: 1/11 (must load first; exposes shared state/helpers used by all later modules).
 */
    const SLOT_META = {
      DPS:   { zh: '輸出/治療統計 (Details)', color: '#ffaf46' },
      ALERT: { zh: '拾取/警報/DBM提醒', color: '#f5eb46' }
    };

    const statusLine = document.getElementById('statusLine');
    const logList = document.getElementById('logList');
    const autoChk = document.getElementById('autoChk');
    const previewChk = document.getElementById('previewChk');
    const previewBox = document.getElementById('previewBox');
    const previewImg = document.getElementById('previewImg');

    let latestLogs = [];
    let activeLogFilter = 'all';
    let activeStatusFilters = new Set();
    let wowProfile = { enabled: true, use_hud_strip: true, use_few_shot: true, max_few_shot: 2, characters: [], rois: { forever: {}, retail: {} } };
    let streamState = null;
    let selectedStage1Mode = 'strip_3frame';
    let activeSlot = 'DPS';
    let calFrameId = '';
    let calImageObj = null;
    let isDragging = false;
    let dragStart = null;
    let dragCurrent = null;
    let modalFrameId = '';
    let atlasEntriesById = new Map();
    let atlasCacheVer = 1;
    let latestPreviewVer = 1;
    let lastPreviewLogKey = '';
    let lastScoutImgKey = '';
    const openModalStack = [];
    let teacherHintResolve = null;

    function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }

    function showToast(message, level = 'info') {
      const stack = document.getElementById('toastStack');
      if (!stack) return;
      const el = document.createElement('div');
      el.className = 'toast-item ' + (level === 'error' ? 'error' : (level === 'ok' ? 'ok' : 'info'));
      el.setAttribute('role', level === 'error' ? 'alert' : 'status');
      el.setAttribute('aria-live', level === 'error' ? 'assertive' : 'polite');
      const txt = document.createElement('span');
      txt.textContent = String(message || '');
      const closeBtn = document.createElement('button');
      closeBtn.type = 'button';
      closeBtn.className = 'toast-close';
      closeBtn.setAttribute('aria-label', '關閉通知');
      closeBtn.textContent = '×';
      let timer = null;
      const remove = () => {
        if (timer) { clearTimeout(timer); timer = null; }
        el.remove();
      };
      closeBtn.addEventListener('click', remove);
      el.appendChild(txt);
      el.appendChild(closeBtn);
      stack.appendChild(el);
      timer = setTimeout(remove, level === 'error' ? 6000 : 4000);
    }

    function openModal(modalEl, focusEl) {
      if (!modalEl) return;
      const prev = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      modalEl.classList.add('open');
      openModalStack.push({ modalEl, prev });
      if (focusEl && typeof focusEl.focus === 'function') {
        setTimeout(() => focusEl.focus(), 0);
      }
    }

    function closeModal(modalEl) {
      if (!modalEl) return;
      modalEl.classList.remove('open');
      for (let i = openModalStack.length - 1; i >= 0; i--) {
        if (openModalStack[i].modalEl === modalEl) {
          const entry = openModalStack.splice(i, 1)[0];
          if (entry.prev && document.body.contains(entry.prev)) {
            entry.prev.focus();
          }
          break;
        }
      }
    }

    function cancelTeacherHintModal() {
      const resolver = teacherHintResolve;
      teacherHintResolve = null;
      closeModal(document.getElementById('teacherHintModal'));
      if (resolver) resolver(null);
    }

    function openTeacherHintModal({ title, desc, placeholder }) {
      const modal = document.getElementById('teacherHintModal');
      const titleEl = document.getElementById('teacherHintModalTitle');
      const descEl = document.getElementById('teacherHintModalDesc');
      const inputEl = document.getElementById('teacherHintInput');
      if (teacherHintResolve) cancelTeacherHintModal();
      titleEl.textContent = title || '🤖 Teacher 人工補充提示';
      descEl.textContent = desc || '';
      inputEl.value = '';
      inputEl.placeholder = placeholder || '例如：目前操作角色為殘虹，正於幻境戰鬥中';
      openModal(modal, inputEl);
      return new Promise(resolve => {
        teacherHintResolve = resolve;
      });
    }

    function getActiveTab() {
      const pane = document.querySelector('.tab-pane.active');
      return pane ? pane.id.replace(/^tab-/, '') : 'logs';
    }

    function switchDebugTab(tabName, scrollId) {
      document.querySelectorAll('.tab-btn').forEach(b => {
        const isActive = b.dataset.tab === tabName;
        b.classList.toggle('active', isActive);
        b.setAttribute('aria-selected', isActive ? 'true' : 'false');
        b.setAttribute('tabindex', isActive ? '0' : '-1');
      });
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.toggle('active', p.id === 'tab-' + tabName));
      if (tabName === 'logs') loadLogs();
      if (tabName === 'stream') loadStreamStatus(true);
      if (tabName === 'game-atlas') loadAtlasProfiles();
      if (tabName === 'wow-cal') {
        loadWowProfile();
        const bChk = document.getElementById('bridgeAutoChk');
        if (bChk && bChk.checked) fetchBridgeTelemetry(false);
      }
      if (tabName === 'wow-samples') loadSamples();
      if (scrollId) {
        setTimeout(() => {
          const el = document.getElementById(scrollId);
          if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }, 40);
      }
    }
    window.switchDebugTab = switchDebugTab;

    window.filterManualSections = () => {
      const q = (document.getElementById('manualSearchInput')?.value || '').trim().toLowerCase();
      document.querySelectorAll('#tab-manual .manual-sec').forEach(sec => {
        const hit = !q || sec.textContent.toLowerCase().includes(q);
        sec.style.display = hit ? '' : 'none';
      });
    };

