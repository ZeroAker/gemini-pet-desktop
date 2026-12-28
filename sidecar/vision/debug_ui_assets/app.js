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

    const STREAM_PRESETS = {
      game_quiet: {
        pipeline_mode: 'single_pass', proactive_max_width: 960, proactive_max_height: 540,
        react_cooldown_sec: 600, ai_quiet_cooldown_sec: 60, interval_sec: 5.0, settle_sec: 1.8, max_stale_sec: 8.0,
        video_cooldown_sec: 300, video_dwell_sec: 25, non_game_cooldown_sec: 0, non_game_quiet_ttl_sec: 120,
        min_cross_scene_gap_sec: 25, wow_death_cooldown_sec: 300, wow_ot_cooldown_sec: 600,
      },
      balanced: {
        pipeline_mode: 'single_pass', proactive_max_width: 1600, proactive_max_height: 900,
        react_cooldown_sec: 180, ai_quiet_cooldown_sec: 60, interval_sec: 5.0, settle_sec: 1.8, max_stale_sec: 10.0,
        video_cooldown_sec: 240, video_dwell_sec: 20, non_game_cooldown_sec: 0, non_game_quiet_ttl_sec: 120,
        min_cross_scene_gap_sec: 25, wow_death_cooldown_sec: 300, wow_ot_cooldown_sec: 600,
      },
      active: {
        pipeline_mode: 'single_pass', proactive_max_width: 1600, proactive_max_height: 900,
        react_cooldown_sec: 90, ai_quiet_cooldown_sec: 30, interval_sec: 4.0, settle_sec: 1.4, max_stale_sec: 10.0,
        video_cooldown_sec: 120, video_dwell_sec: 12, non_game_cooldown_sec: 90, non_game_quiet_ttl_sec: 60,
        min_cross_scene_gap_sec: 15, wow_death_cooldown_sec: 180, wow_ot_cooldown_sec: 300,
      },
      focus: {
        pipeline_mode: 'single_pass', proactive_max_width: 1600, proactive_max_height: 900,
        react_cooldown_sec: 600, ai_quiet_cooldown_sec: 180, interval_sec: 6.0, settle_sec: 2.0, max_stale_sec: 10.0,
        video_cooldown_sec: 600, video_dwell_sec: 35, non_game_cooldown_sec: 480, non_game_quiet_ttl_sec: 300,
        min_cross_scene_gap_sec: 45, wow_death_cooldown_sec: 300, wow_ot_cooldown_sec: 900,
      },
    };

    window.applyStreamPreset = async (name) => {
      const p = STREAM_PRESETS[name];
      if (!p) return;
      const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = String(v); };
      setVal('stPipelineModeSel', p.pipeline_mode);
      setVal('stProactiveResSel', `${p.proactive_max_width}x${p.proactive_max_height}`);
      setVal('stCooldownInput', p.react_cooldown_sec);
      setVal('stAiQuietCooldownInput', p.ai_quiet_cooldown_sec);
      setVal('stIntervalInput', p.interval_sec);
      setVal('stSettleInput', p.settle_sec);
      setVal('stMaxStaleInput', p.max_stale_sec);
      setVal('stVideoCooldownInput', p.video_cooldown_sec);
      setVal('stVideoDwellInput', p.video_dwell_sec);
      setVal('stNonGameCooldownInput', p.non_game_cooldown_sec);
      setVal('stNonGameQuietTtlInput', p.non_game_quiet_ttl_sec);
      setVal('stCrossSceneGapInput', p.min_cross_scene_gap_sec);
      setVal('stWowDeathCooldownInput', p.wow_death_cooldown_sec);
      setVal('stWowOtCooldownInput', p.wow_ot_cooldown_sec);
      syncLegacyTwoStageDim();
      await saveStreamConfig(p);
    };

    function syncLegacyTwoStageDim() {
      const blk = document.getElementById('legacyTwoStageBlock');
      const mode = document.getElementById('stPipelineModeSel')?.value || 'single_pass';
      if (blk) blk.classList.toggle('legacy-dim', mode === 'single_pass');
    }

    function renderHeaderPills(st) {
      const el = document.getElementById('hdrPills');
      if (!el || !st) return;
      el.innerHTML = [
        `<span class="hpill ok">模型: ${esc(st.model || '-')}</span>`,
        `<span class="hpill ${st.online ? 'ok' : 'err'}">Ollama: ${st.online ? '線上' : '離線'}</span>`,
        `<span class="hpill ${st.streamActive ? 'ok' : 'warn'}">主動監測: ${st.streamActive ? '運行中 (' + esc(st.streamPipelineMode || st.streamMode || '') + ')' : '待命'}</span>`,
        `<span class="hpill">圖鑑: ${esc(st.atlasEntitiesCount ?? 0)}</span>`,
        `<span class="hpill">範例: ${esc(st.multiSamplesCount ?? 0)} (草稿 ${esc(st.multiDraftsCount ?? 0)})</span>`,
      ].join('');
    }

    function renderLogsQuickBar(st) {
      const chipsEl = document.getElementById('logsQuickChips');
      const btnEl = document.getElementById('logsQuickToggleBtn');
      if (!chipsEl || !st) return;
      const cfg = st.config || {};
      const scCd = st.scene_cooldowns_remaining || {};
      const videoCdTxt = (parseInt(cfg.video_cooldown_sec || 0, 10) > 0) ? `${cfg.video_cooldown_sec}s` : `全局 ${cfg.react_cooldown_sec ?? 120}s`;
      const parts = [
        `<span class="hpill ${st.active && !st.paused ? 'ok' : 'warn'}">${st.active ? (st.paused ? '⏸️ 已暫停' : '🟢 監測中') : '⚪ 待命'}</span>`,
        `<span class="hpill">遊戲冷卻: ${esc(st.cooldown_remaining_sec || 0)}s / ${esc(cfg.react_cooldown_sec ?? 120)}s</span>`,
        `<span class="hpill">影片冷卻: ${esc(scCd.video || 0)}s / ${esc(videoCdTxt)}</span>`,
        `<span class="hpill">AI 靜音: ${esc(cfg.ai_quiet_cooldown_sec ?? 60)}s</span>`,
        `<span class="hpill">quiet 防重: ${esc(cfg.non_game_quiet_ttl_sec ?? 120)}s</span>`,
      ];
      if (st.stats && st.stats.last_skip_reason) {
        parts.push(`<span class="hpill">近期跳過: ${esc(st.stats.last_skip_reason)}</span>`);
      }
      chipsEl.innerHTML = parts.join('');
      if (btnEl) btnEl.textContent = st.runtime_active ? '⏸️ 暫停監測' : '▶️ 啟動監測';
    }

    window.toggleStreamRuntimeQuick = async () => {
      if (!streamState) await loadStreamStatus(false);
      const nextActive = !(streamState && streamState.runtime_active);
      await saveStreamConfig({ runtime_active: nextActive });
      await loadLogs();
    };

    window.runQuickTestOnce = async () => {
      const chipsEl = document.getElementById('logsQuickChips');
      if (chipsEl) chipsEl.insertAdjacentHTML('beforeend', '<span class="hpill warn" id="quickRunPill">試跑中...</span>');
      try {
        await fetch('/v1/vision/stream/test-once', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ force_stage2: false })
        });
      } finally {
        await loadLogs();
      }
    };

    // Tabs + keyboard navigation (ArrowLeft / ArrowRight / Home / End)
    const tabButtons = Array.from(document.querySelectorAll('.tab-btn'));
    tabButtons.forEach(btn => {
      btn.onclick = () => switchDebugTab(btn.dataset.tab);
    });
    const tabListEl = document.querySelector('.tabs[role="tablist"]');
    if (tabListEl) {
      tabListEl.addEventListener('keydown', e => {
        const idx = tabButtons.indexOf(document.activeElement);
        if (idx === -1) return;
        let nextIdx = -1;
        if (e.key === 'ArrowRight') nextIdx = (idx + 1) % tabButtons.length;
        else if (e.key === 'ArrowLeft') nextIdx = (idx - 1 + tabButtons.length) % tabButtons.length;
        else if (e.key === 'Home') nextIdx = 0;
        else if (e.key === 'End') nextIdx = tabButtons.length - 1;
        if (nextIdx >= 0) {
          e.preventDefault();
          const target = tabButtons[nextIdx];
          target.focus();
          switchDebugTab(target.dataset.tab);
        }
      });
    }

    const manualSearchEl = document.getElementById('manualSearchInput');
    if (manualSearchEl) manualSearchEl.addEventListener('input', filterManualSections);

    previewChk.onchange = () => {
      previewBox.style.display = previewChk.checked ? 'block' : 'none';
      if (previewChk.checked) {
        latestPreviewVer += 1;
        previewImg.src = '/v1/vision/latest-frame?v=' + latestPreviewVer;
      }
    };

    document.querySelectorAll('#logFilterBar .filter-btn').forEach(btn => {
      btn.onclick = () => {
        activeLogFilter = btn.dataset.filter || 'all';
        document.querySelectorAll('#logFilterBar .filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        renderFilteredLogs();
      };
    });

    function syncStatusFilterButtons() {
      document.querySelectorAll('#statusFilterBar .filter-btn').forEach(btn => {
        const st = btn.dataset.status;
        if (st === 'all') {
          btn.classList.toggle('active', activeStatusFilters.size === 0);
        } else {
          btn.classList.toggle('active', activeStatusFilters.has(st));
        }
      });
    }

    document.querySelectorAll('#statusFilterBar .filter-btn').forEach(btn => {
      btn.onclick = () => {
        const st = btn.dataset.status;
        if (st === 'all') {
          activeStatusFilters.clear();
        } else if (activeStatusFilters.has(st)) {
          activeStatusFilters.delete(st);
        } else {
          activeStatusFilters.add(st);
        }
        syncStatusFilterButtons();
        renderFilteredLogs();
      };
    });

    let lastLogsRenderSig = '';
    let lastDraftsRenderSig = '';
    let lastSamplesRenderSig = '';
    let lastAtlasCandsRenderSig = '';

    function isUserInteractingInside(el) {
      if (!el) return false;
      const active = document.activeElement;
      if (active && el.contains(active) && (active.tagName === 'TEXTAREA' || active.tagName === 'INPUT' || active.tagName === 'SELECT')) {
        return true;
      }
      const sel = window.getSelection && window.getSelection();
      if (sel && !sel.isCollapsed && sel.anchorNode && el.contains(sel.anchorNode)) {
        return true;
      }
      return false;
    }

    function renderFilteredLogs(force = false) {
      const kindMatched = latestLogs
        .map((it, origIdx) => ({ it, origIdx }))
        .filter(({ it }) => activeLogFilter === 'all' || (it.kind || '') === activeLogFilter);

      const stCounts = { react: 0, bubble_shown: 0, bubble_missed: 0, trigger: 0, pass: 0, quiet: 0, ok: 0, skipped_static: 0, blocked: 0 };
      kindMatched.forEach(({ it }) => {
        const s = String(it.status || '').toLowerCase();
        if (s in stCounts) stCounts[s] += 1;
        if (it.bubble_status === 'shown') stCounts.bubble_shown += 1;
        if (s === 'react' && it.bubble_status && it.bubble_status !== 'shown' && it.bubble_status !== 'pending') stCounts.bubble_missed += 1;
      });
      Object.entries(stCounts).forEach(([k, v]) => {
        const el = document.getElementById('stCnt_' + k);
        if (el) el.textContent = v > 0 ? `(${v})` : '';
      });

      const filtered = activeStatusFilters.size === 0
        ? kindMatched
        : kindMatched.filter(({ it }) => {
            const s = String(it.status || '').toLowerCase();
            if (activeStatusFilters.has(s)) return true;
            if (activeStatusFilters.has('bubble_shown') && it.bubble_status === 'shown') return true;
            if (activeStatusFilters.has('bubble_missed') && s === 'react' && it.bubble_status && it.bubble_status !== 'shown' && it.bubble_status !== 'pending') return true;
            return false;
          });

      if (!force && isUserInteractingInside(logList)) return;
      const logsSig = activeLogFilter + '|' + Array.from(activeStatusFilters).sort().join(',') + '|' +
        filtered.map(({ it }) => `${it.ts}|${it.kind}|${it.status}|${it.bubble_status || ''}|${it.bubble_reason || ''}|${(it.bubble_reply || '').slice(0, 16)}|${it.frame_id || ''}|${it.elapsed_ms || ''}|${(it.summary || '').slice(0, 24)}`).join(';');
      if (!force && logsSig === lastLogsRenderSig) return;
      lastLogsRenderSig = logsSig;

      if (!filtered.length) {
        logList.innerHTML = '<div class="empty">此篩選條件下暫無觀察紀錄。</div>';
        return;
      }
      logList.innerHTML = filtered.map(({ it, origIdx }) => {
        const kws = (it.keywords || []).map(k => `<span class="kw">#${esc(k)}</span>`).join('');
        const evs = (it.visible_evidence || []).length ? `<div class="ev">🔎 畫面證據：${(it.visible_evidence || []).map(esc).join(' ｜ ')}</div>` : '';
        const body = it.summary ? `<div class="summary">${esc(it.summary)}</div>` : (it.reason ? `<div class="summary">🛡️ 已略過：${esc(it.reason)}</div>` : `<div class="summary">畫面靜止未變化（diff=${esc(it.frame_diff)}），跳過 VLM。</div>`);
        let wowChips = '';
        if (it.wow_state) {
          const ws = it.wow_state;
          const p = ws.player_self || {};
          const t = ws.target_entity || {};
          wowChips = `<div class="wow-chips">
            <span class="wchip">🎬 ${esc(ws.scene_mode)}</span>
            ${ws.telemetry_source === 'addon_bridge+vlm_visual' ? '<span class="wchip" style="border-color:#2ecc71;color:#8ff5b5;">🔌 Bridge + 👁️ 畫面雙軌</span>' : (ws.telemetry_source === 'addon_bridge' ? '<span class="wchip" style="border-color:#4bd7f5;color:#9de8ff;">🔌 Bridge 瞬發</span>' : '')}
            ${ws.zone_name ? `<span class="wchip zone">🗺️ ${esc(ws.zone_name)}</span>` : ''}
            ${ws.mplus && ws.mplus.active && ws.mplus.level > 0 ? `<span class="wchip" style="border-color:#ffaf46;color:#ffd479;">🔑 M+${esc(ws.mplus.level)} ${esc(ws.mplus.timer_display || '')}${ws.mplus.deaths > 0 ? ' · 死亡' + esc(ws.mplus.deaths) : ''}</span>` : ''}
            <span class="wchip player">🧙‍♂️ 主人: ${esc(p.name || '(未讀到)')}${p.hp_pct >= 0 ? ' ' + p.hp_pct + '%' : ''} [${esc(p.status || 'unknown')}]</span>
            ${t.name ? `<span class="wchip target">🎯 目標(${esc(t.kind)}): ${esc(t.name)}${t.hp_pct >= 0 ? ' ' + t.hp_pct + '%' : ''}</span>` : '<span class="wchip">🎯 無目標</span>'}
            ${ws.visual_scene ? `<span class="wchip" style="border-color:#7c6ff7;color:#dcd6ff;">👁️ 畫面所見: ${esc(ws.visual_scene)}</span>` : ''}
            ${(ws.party_count != null && ws.party_count >= 0) ? `<span class="wchip">👥 人數: ${ws.party_count}人 (${esc(ws.group_mode)})</span>` : (ws.group_mode && ws.group_mode !== 'unknown' ? `<span class="wchip">👥 ${esc(ws.group_mode)}</span>` : '')}
            ${(it.wow_roi_slots || []).length ? `<span class="wchip">📐 ROI: ${esc(it.wow_roi_slots.join(','))}</span>` : ''}
            ${it.wow_few_shot_count ? `<span class="wchip">📚 Few-Shot: ${it.wow_few_shot_count}</span>` : ''}
          </div>`;
        }
        let atlasChips = '';
        if (it.game_atlas && typeof it.game_atlas === 'object') {
          const ga = it.game_atlas;
          atlasChips = `<div class="wow-chips">
            <span class="wchip" style="border-color:#7c6ff7;color:#dcd6ff;">🎮 圖鑑 (${esc(ga.elapsed_ms || 0)}ms)</span>
            ${ga.active_char ? `<span class="wchip player">⭐ 操作角色: ${esc(ga.active_char)} (${Math.round((ga.active_score || 0) * 100)}%)</span>` : ''}
            ${(ga.squad || []).length ? `<span class="wchip zone">👥 隊伍: ${esc(ga.squad.join('、'))}</span>` : ''}
            ${(ga.others || []).length ? `<span class="wchip target">🎯 辨識物件: ${esc(ga.others.join('、'))}</span>` : ''}
          </div>`;
        }
        const ocrObj = (it.ocr_texts && typeof it.ocr_texts === 'object' && Object.keys(it.ocr_texts).length)
          ? it.ocr_texts
          : (it.wow_ocr_texts && typeof it.wow_ocr_texts === 'object' ? it.wow_ocr_texts : null);
        const ocrEntries = ocrObj
          ? Object.entries(ocrObj).filter(([_, v]) => v)
          : [];
        const ocrMsVal = it.ocr_ms || it.wow_ocr_ms || 0;
        const ocrBox = ocrEntries.length
          ? `<div class="ev" style="border-left-color:#4bd7f5;background:rgba(75,215,245,0.08);color:#b7ecff;">🔤 4K OCR (${esc(ocrMsVal)}ms)：${ocrEntries.map(([k, v]) => `[${esc(k)}] ${esc(v)}`).join(' ｜ ')}</div>`
          : '';
        const teacherBtn = it.frame_id
          ? `<button type="button" data-action="send-frame-teacher" data-idx="${origIdx}" style="font-size:11px;padding:3px 8px;" title="把此幀送交雲端 Gemini 4 Teacher 標註並加入 Stage B 訓練集">🤖 Teacher 標註</button>`
          : '';
        const correctBtn = it.frame_id
          ? `<div class="row" style="margin-left:auto;gap:6px;">${teacherBtn}${it.wow_state ? `<button type="button" data-action="open-correct-modal" data-idx="${origIdx}">✏️ 修正 WoW 範例</button>` : ''}</div>`
          : '';
        const scoutBadge = it.kind === 'proactive' && it.scout_event
          ? `<span class="badge b-trigger">⚡ 由 STREAM 觸發: ${esc(it.scout_event)} (${esc(it.scout_ms || 0)}ms · ${esc(it.scout_mode || '')})</span>`
          : (it.kind === 'stream' && it.scout_mode ? `<span class="badge b-quiet">${esc(it.scout_mode)}</span>` : '');
        const bStatus = String(it.bubble_status || '');
        const bReason = it.bubble_reason ? `：${esc(it.bubble_reason)}` : '';
        const bMeta = [it.bubble_model, it.bubble_latency_ms ? `${it.bubble_latency_ms}ms` : ''].filter(Boolean).join(' · ');
        let bubbleBadge = '';
        if (bStatus === 'shown') {
          bubbleBadge = `<span class="badge b-bubble-shown" title="${esc(bMeta)}">💬 已顯示 BUBBLE${bMeta ? ' (' + esc(bMeta) + ')' : ''}</span>`;
        } else if (bStatus === 'ai_quiet') {
          bubbleBadge = `<span class="badge b-bubble-quiet" title="雲端/本機反應模型決定保持靜默${bReason}">🤫 未顯示 BUBBLE (AI 靜音${bReason})</span>`;
        } else if (bStatus === 'skipped') {
          bubbleBadge = `<span class="badge b-bubble-skipped" title="桌面端略過顯示${bReason}">⏭️ 未顯示 BUBBLE${bReason}</span>`;
        } else if (bStatus === 'error') {
          bubbleBadge = `<span class="badge b-bubble-error" title="顯示失敗${bReason}">⚠️ BUBBLE 失敗${bReason}</span>`;
        } else if (bStatus === 'pending') {
          bubbleBadge = `<span class="badge b-bubble-pending" title="已送交桌面端等待 BFF 回覆（舊版本未回報時亦會停留於此）">⏳ BUBBLE 待回報</span>`;
        }
        const bubbleReplyBox = (bStatus === 'shown' && it.bubble_reply)
          ? `<div class="bubble-reply-box">💬 實際顯示：${esc(it.bubble_reply)}</div>`
          : '';
        return `<div class="card">
          <div class="row">
            <span class="meta">${esc(it.ts)}</span>
            <span class="badge b-${esc(it.status)}">${esc((it.kind || '').toUpperCase())} · ${esc((it.status || '').toUpperCase())}</span>
            ${bubbleBadge}
            ${it.wow_version ? `<span class="badge b-wow">⚔️ WoW ${esc(it.wow_version.toUpperCase())}</span>` : ''}
            ${scoutBadge}
            ${it.hint_matched ? `<span class="badge b-quiet">🏷️ ${esc(it.hint_matched)}</span>` : ''}
            ${it.sensitivity ? `<span class="meta">mode: ${esc(it.sensitivity)}</span>` : ''}
            ${it.resolution ? `<span class="meta">${esc(it.resolution)}</span>` : ''}
            ${it.elapsed_ms ? `<span class="meta">${esc(it.elapsed_ms)} ms</span>` : ''}
            ${it.mood_hint ? `<span class="meta">mood: ${esc(it.mood_hint)}</span>` : ''}
            ${correctBtn}
          </div>
          <div class="app">${esc(it.app_title || '(無視窗標題)')}</div>
          ${wowChips}
          ${atlasChips}
          ${ocrBox}
          ${evs}
          ${body}
          ${bubbleReplyBox}
          ${kws ? `<div class="kws">${kws}</div>` : ''}
        </div>`;
      }).join('');
    }

    async function loadLogs() {
      try {
        const [stRes, lgRes] = await Promise.all([fetch('/v1/vision/status'), fetch('/v1/vision/logs')]);
        const st = await stRes.json();
        const lg = await lgRes.json();
        renderHeaderPills(st);
        statusLine.textContent = `後端: ${st.captureBackend} | 裁切: ${st.cropMode} | 圖鑑引擎: ${st.atlasBackend || 'cv'}`;
        if (document.getElementById('tab-stream').classList.contains('active') || document.getElementById('tab-logs').classList.contains('active')) {
          loadStreamStatus(false);
        }
        if (document.getElementById('tab-game-atlas').classList.contains('active') && currentAtlasProfile) {
          loadAtlasCandidates(currentAtlasProfile.id);
        }
        if (document.getElementById('tab-wow-samples').classList.contains('active')) {
          loadSamples(false);
        }
        latestLogs = lg.logs || [];
        if (previewChk.checked) {
          const curPreviewKey = latestLogs.length ? String(latestLogs[0].frame_id || latestLogs[0].ts || '') : '';
          if (curPreviewKey && curPreviewKey !== lastPreviewLogKey) {
            lastPreviewLogKey = curPreviewKey;
            latestPreviewVer += 1;
            previewImg.src = '/v1/vision/latest-frame?v=' + latestPreviewVer;
          }
        }
        const c = lg.counts || {};
        document.getElementById('cntAll').textContent = `(${c.all ?? latestLogs.length})`;
        document.getElementById('cntProactive').textContent = `(${c.proactive ?? 0})`;
        document.getElementById('cntStream').textContent = `(${c.stream ?? 0})`;
        document.getElementById('cntCapture').textContent = `(${c.capture ?? 0})`;
        renderFilteredLogs();
      } catch (e) {
        statusLine.textContent = '無法連線至 Sidecar：' + e.message;
      }
    }

    // ==================== Stream Watcher (Plan A) ====================
    function renderStage1ModeButtons() {
      document.getElementById('stModeSingleBtn').classList.toggle('active', selectedStage1Mode === 'single_lowres');
      document.getElementById('stModeStripBtn').classList.toggle('active', selectedStage1Mode === 'strip_3frame');
    }

    async function loadStreamStatus(syncInputs) {
      try {
        const res = await fetch('/v1/vision/stream/status');
        const st = await res.json();
        streamState = st;
        const cfg = st.config || {};
        const stats = st.stats || {};
        document.getElementById('streamCfgPath').textContent = '📄 ' + (st.config_path || '');
        if (syncInputs) {
          document.getElementById('stEnabledChk').checked = Boolean(cfg.enabled);
          document.getElementById('stPipelineModeSel').value = cfg.pipeline_mode || 'single_pass';
          const pw = parseInt(cfg.proactive_max_width || 0, 10);
          const ph = parseInt(cfg.proactive_max_height || 0, 10);
          const resKey = (pw >= 640 && ph >= 360) ? `${pw}x${ph}` : '0x0';
          const resSel = document.getElementById('stProactiveResSel');
          if (resSel) resSel.value = Array.from(resSel.options).some(o => o.value === resKey) ? resKey : '0x0';
          selectedStage1Mode = cfg.stage1_mode === 'strip_3frame' ? 'strip_3frame' : 'single_lowres';
          renderStage1ModeButtons();
          document.getElementById('stIntervalInput').value = String(cfg.interval_sec ?? 4);
          document.getElementById('stCooldownInput').value = String(cfg.react_cooldown_sec ?? 120);
          document.getElementById('stSettleInput').value = String(cfg.settle_sec ?? 1.8);
          document.getElementById('stMaxStaleInput').value = String(cfg.max_stale_sec ?? 12);
          document.getElementById('stGlobalDiffInput').value = String(cfg.diff_threshold ?? 2.2);
          document.getElementById('stRoiDiffInput').value = String(cfg.roi_diff_threshold ?? 2.6);
          const aiQuietCdEl = document.getElementById('stAiQuietCooldownInput');
          if (aiQuietCdEl) aiQuietCdEl.value = String(cfg.ai_quiet_cooldown_sec ?? 60);
          const vCdEl = document.getElementById('stVideoCooldownInput');
          if (vCdEl) vCdEl.value = String(cfg.video_cooldown_sec ?? 300);
          const vDwEl = document.getElementById('stVideoDwellInput');
          if (vDwEl) vDwEl.value = String(cfg.video_dwell_sec ?? 20);
          const ngCdEl = document.getElementById('stNonGameCooldownInput');
          if (ngCdEl) ngCdEl.value = String(cfg.non_game_cooldown_sec ?? 0);
          const ngQTtlEl = document.getElementById('stNonGameQuietTtlInput');
          if (ngQTtlEl) ngQTtlEl.value = String(cfg.non_game_quiet_ttl_sec ?? 120);
          const crossGapEl = document.getElementById('stCrossSceneGapInput');
          if (crossGapEl) crossGapEl.value = String(cfg.min_cross_scene_gap_sec ?? 25);
          const ocrIntEl = document.getElementById('stNonGameOcrIntervalInput');
          if (ocrIntEl) ocrIntEl.value = String(cfg.non_game_ocr_min_interval_sec ?? 4);
          const ocrChkEl = document.getElementById('stNonGameOcrChk');
          if (ocrChkEl) ocrChkEl.checked = cfg.non_game_ocr_enabled !== false;
          const deathCdEl = document.getElementById('stWowDeathCooldownInput');
          if (deathCdEl) deathCdEl.value = String(cfg.wow_death_cooldown_sec ?? 300);
          const otCdEl = document.getElementById('stWowOtCooldownInput');
          if (otCdEl) otCdEl.value = String(cfg.wow_ot_cooldown_sec ?? 600);
          const otGrpEl = document.getElementById('stWowOtMinGroupInput');
          if (otGrpEl) otGrpEl.value = String(cfg.wow_ot_min_group ?? 3);
          document.getElementById('stHiresSourceSel').value = cfg.hires_source || 'trigger_frame';
          document.getElementById('stWowOnlyChk').checked = Boolean(cfg.wow_only);
          syncLegacyTwoStageDim();
        }
        renderLogsQuickBar(st);
        const ovActive = st.runtime_overrides_active || {};
        const ovNoteEl = document.getElementById('stCooldownOvNote');
        if (ovNoteEl) {
          if (ovActive.react_cooldown_sec != null) {
            ovNoteEl.style.display = 'block';
            ovNoteEl.textContent = `ℹ️ 桌面寵設定視窗目前正在覆寫「命中後反應冷卻」為 ${ovActive.react_cooldown_sec} 秒` + (ovActive.sensitivity ? `、「敏感度」為 ${ovActive.sensitivity}` : '') + '。若需修改請同步更新桌面寵設定。';
          } else {
            ovNoteEl.style.display = 'none';
          }
        }
        const runBtn = document.getElementById('toggleStreamRunBtn');
        runBtn.textContent = st.runtime_active ? '⏸️ 暫停背景監測' : '▶️ 立即啟動背景監測';

        const resText = (cfg.proactive_max_width >= 640 && cfg.proactive_max_height >= 360)
          ? `${cfg.proactive_max_width}×${cfg.proactive_max_height}`
          : '跟隨設定';
        document.getElementById('streamMetricChips').innerHTML = `
          <span class="wchip ${st.active ? 'player' : ''}">狀態: ${st.active ? (st.paused ? '⏸️ 暫停' : '🟢 運行中') : '⚪ 待命'}</span>
          <span class="wchip zone">模式: ${esc(cfg.pipeline_mode || 'single_pass')}</span>
          <span class="wchip">解析度: ${esc(resText)}</span>
          <span class="wchip">掃描: ${stats.ticks || 0} (靜止 ${stats.skipped_static || 0} / 冷卻 ${stats.skipped_cooldown || 0} / 穩窗 ${stats.skipped_settling || 0} / 過期 ${stats.skipped_stale || 0})</span>
          <span class="wchip target">觸發: ${stats.triggers || 0} 次 (${stats.last_hires_ms || 0} ms)</span>
          <span class="wchip">Diff: 全 ${stats.last_global_diff || 0} / ROI ${stats.last_roi_diff || 0}</span>
        `;
        const scRem = st.scene_cooldowns_remaining || {};
        const scChips = [
          `<span class="wchip">全局／遊戲冷卻剩餘: ${st.cooldown_remaining_sec || 0}s</span>`,
          ...Object.entries(scRem).map(([k, v]) => `<span class="wchip zone">${esc(k)} 剩餘: ${esc(v)}s</span>`),
        ];
        if (stats.last_skip_reason) scChips.push(`<span class="wchip">最近跳過: ${esc(stats.last_skip_reason)}</span>`);
        const cdBox = document.getElementById('streamCooldownChips');
        if (cdBox) cdBox.innerHTML = scChips.join('');

        const last = stats.last_scout_result;
        const box = document.getElementById('streamLastScoutBox');
        if (last) {
          box.textContent = `[${last.ts}] (${last.mode} · ${last.resolution}) → trigger=${last.trigger ? 'TRUE ⚡' : 'false'} | event=${last.event_type} | 原因：${last.reason || '(無)'}`;
          const scoutKey = `${last.ts || ''}_${last.mode || ''}_${last.resolution || ''}_${last.event_type || ''}`;
          if (scoutKey !== lastScoutImgKey) {
            lastScoutImgKey = scoutKey;
            document.getElementById('streamScoutPreviewImg').src = '/v1/vision/stream/last-scout?v=' + encodeURIComponent(scoutKey);
          }
        } else if (stats.last_error) {
          box.textContent = '⚠️ 最近錯誤：' + stats.last_error;
        }
      } catch (e) {
        document.getElementById('streamStatusMsg').textContent = '⚠️ 讀取串流狀態失敗：' + e.message;
      }
    }

    async function saveStreamConfig(extraFields) {
      const resRaw = (document.getElementById('stProactiveResSel')?.value || '0x0').split('x');
      const pw = parseInt(resRaw[0], 10) || 0;
      const ph = parseInt(resRaw[1], 10) || 0;
      const payload = {
        enabled: document.getElementById('stEnabledChk').checked,
        pipeline_mode: document.getElementById('stPipelineModeSel').value || 'single_pass',
        proactive_max_width: pw,
        proactive_max_height: ph,
        stage1_mode: selectedStage1Mode,
        interval_sec: parseFloat(document.getElementById('stIntervalInput').value) || 4.0,
        react_cooldown_sec: parseInt(document.getElementById('stCooldownInput').value, 10) || 120,
        ai_quiet_cooldown_sec: (() => {
          const v = parseInt(document.getElementById('stAiQuietCooldownInput')?.value, 10);
          return Number.isFinite(v) ? v : 60;
        })(),
        video_cooldown_sec: (() => {
          const v = parseInt(document.getElementById('stVideoCooldownInput')?.value, 10);
          return Number.isFinite(v) ? v : 300;
        })(),
        video_dwell_sec: parseFloat(document.getElementById('stVideoDwellInput')?.value) || 20.0,
        non_game_cooldown_sec: (() => {
          const v = parseInt(document.getElementById('stNonGameCooldownInput')?.value, 10);
          return Number.isFinite(v) ? v : 0;
        })(),
        non_game_quiet_ttl_sec: (() => {
          const v = parseInt(document.getElementById('stNonGameQuietTtlInput')?.value, 10);
          return Number.isFinite(v) ? v : 120;
        })(),
        min_cross_scene_gap_sec: parseInt(document.getElementById('stCrossSceneGapInput')?.value, 10) || 25,
        non_game_ocr_min_interval_sec: parseFloat(document.getElementById('stNonGameOcrIntervalInput')?.value) || 4.0,
        non_game_ocr_enabled: document.getElementById('stNonGameOcrChk') ? document.getElementById('stNonGameOcrChk').checked : true,
        settle_sec: parseFloat(document.getElementById('stSettleInput').value) || 1.8,
        max_stale_sec: parseFloat(document.getElementById('stMaxStaleInput').value) || 12.0,
        diff_threshold: parseFloat(document.getElementById('stGlobalDiffInput').value) || 2.2,
        roi_diff_threshold: parseFloat(document.getElementById('stRoiDiffInput').value) || 2.6,
        wow_death_cooldown_sec: (() => {
          const v = parseInt(document.getElementById('stWowDeathCooldownInput')?.value, 10);
          return Number.isFinite(v) ? v : 300;
        })(),
        wow_ot_cooldown_sec: (() => {
          const v = parseInt(document.getElementById('stWowOtCooldownInput')?.value, 10);
          return Number.isFinite(v) ? v : 600;
        })(),
        wow_ot_min_group: parseInt(document.getElementById('stWowOtMinGroupInput')?.value, 10) || 3,
        hires_source: document.getElementById('stHiresSourceSel').value,
        wow_only: document.getElementById('stWowOnlyChk').checked,
        ...(extraFields || {})
      };
      const res = await fetch('/v1/vision/stream/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      const msg = document.getElementById('streamStatusMsg');
      if (data.ok) {
        msg.textContent = '✅ 串流設定已儲存並熱生效！（' + new Date().toLocaleTimeString() + '）';
        loadStreamStatus(true);
      } else {
        msg.textContent = '⚠️ 儲存失敗：' + (data.error || 'unknown');
      }
    }

    document.getElementById('stPipelineModeSel').onchange = () => syncLegacyTwoStageDim();
    document.getElementById('stModeSingleBtn').onclick = () => { selectedStage1Mode = 'single_lowres'; renderStage1ModeButtons(); saveStreamConfig(); };
    document.getElementById('stModeStripBtn').onclick = () => { selectedStage1Mode = 'strip_3frame'; renderStage1ModeButtons(); saveStreamConfig(); };
    document.getElementById('saveStreamCfgBtn').onclick = () => saveStreamConfig();
    document.getElementById('toggleStreamRunBtn').onclick = () => {
      const nextActive = !(streamState && streamState.runtime_active);
      saveStreamConfig({ runtime_active: nextActive });
    };
    document.getElementById('testScoutOnceBtn').onclick = async () => {
      const msg = document.getElementById('streamStatusMsg');
      msg.textContent = '⚡ 正在試跑一次 Stage 1 快篩...';
      const res = await fetch('/v1/vision/stream/test-once', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force_stage2: false })
      });
      const data = await res.json();
      msg.textContent = data.ok ? ('✅ 完成：stage=' + data.stage) : ('⚠️ ' + (data.error || 'failed'));
      loadStreamStatus(false);
      loadLogs();
    };
    document.getElementById('testFullCascadeBtn').onclick = async () => {
      const msg = document.getElementById('streamStatusMsg');
      msg.textContent = '🔥 正在強制試跑 Stage 1 → 4K Stage 2 完整精讀...';
      const res = await fetch('/v1/vision/stream/test-once', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force_stage2: true })
      });
      const data = await res.json();
      msg.textContent = data.ok ? ('✅ 完整精讀完成！可切換到「即時觀察日誌」查看結果') : ('⚠️ ' + (data.error || 'failed'));
      loadStreamStatus(false);
      loadLogs();
    };

    // ==================== WoW Calibrator ====================
    const calVersionSelect = document.getElementById('calVersionSelect');
    const roiCanvas = document.getElementById('roiCanvas');
    const ctx2d = roiCanvas.getContext('2d');

    function renderSlotButtons() {
      const bar = document.getElementById('slotBtnBar');
      bar.innerHTML = Object.entries(SLOT_META).map(([k, info]) => {
        const active = k === activeSlot ? 'active' : '';
        return `<button type="button" class="slot-btn ${active}" data-slot="${k}" style="border-color:${info.color};">
          <span style="color:${info.color};">●</span> [${k}] ${info.zh}
        </button>`;
      }).join('');
      bar.querySelectorAll('.slot-btn').forEach(b => {
        b.onclick = () => { activeSlot = b.dataset.slot; renderSlotButtons(); };
      });
    }

    function getCurrentRois() {
      const ver = calVersionSelect.value || 'forever';
      if (!wowProfile.rois) wowProfile.rois = { forever: {}, retail: {} };
      if (!wowProfile.rois[ver]) wowProfile.rois[ver] = {};
      return wowProfile.rois[ver];
    }

    function renderCharList() {
      const el = document.getElementById('charList');
      const chars = wowProfile.characters || [];
      if (!chars.length) {
        el.innerHTML = '<div class="meta" style="margin-bottom:6px;">尚未新增角色（建議填寫你常用角色名）</div>';
        return;
      }
      el.innerHTML = chars.map((c, idx) => `<div class="char-row">
        <span><strong>${esc(c.name)}</strong> ${c.class ? '(' + esc(c.class) + (c.role ? '/' + esc(c.role) : '') + ')' : ''} <span class="badge b-quiet">${esc(c.version || 'all')}</span></span>
        <button type="button" class="danger" style="padding:2px 7px;" data-action="remove-char" data-idx="${idx}" aria-label="移除角色 ${esc(c.name)}">✕</button>
      </div>`).join('');
    }
    window.removeChar = (idx) => { wowProfile.characters.splice(idx, 1); renderCharList(); };

    function renderRoiCoordList() {
      const ver = calVersionSelect.value || 'forever';
      document.getElementById('roiVerBadge').textContent = ver;
      const rois = getCurrentRois();
      const el = document.getElementById('roiCoordList');
      el.innerHTML = Object.entries(SLOT_META).map(([slot, info]) => {
        const box = rois[slot];
        const coordTxt = box ? `[${box.join(', ')}]` : '(未設定)';
        return `<div class="roi-item">
          <span><strong style="color:${info.color};">[${slot}]</strong> ${coordTxt}</span>
          ${box ? `<button type="button" style="padding:2px 7px;" data-action="clear-single-roi" data-slot="${esc(slot)}">清除</button>` : ''}
        </div>`;
      }).join('');
    }
    window.clearSingleRoi = (slot) => { delete getCurrentRois()[slot]; renderRoiCoordList(); drawCanvas(); };

    function drawCanvas() {
      const w = roiCanvas.width;
      const h = roiCanvas.height;
      ctx2d.clearRect(0, 0, w, h);
      ctx2d.fillStyle = '#070910';
      ctx2d.fillRect(0, 0, w, h);
      if (calImageObj) {
        ctx2d.drawImage(calImageObj, 0, 0, w, h);
      } else {
        ctx2d.fillStyle = '#7f8eb3';
        ctx2d.font = '15px sans-serif';
        ctx2d.fillText('請點擊右上角「⏱️ 3 秒後擷取 WoW 畫面」或「🖼️ 載入最新 WoW 幀」以開始框選', 28, h / 2);
      }
      const rois = getCurrentRois();
      Object.entries(rois).forEach(([slot, box]) => {
        if (!box || box.length !== 4) return;
        const info = SLOT_META[slot] || { color: '#ffffff' };
        const x1 = (box[0] / 1000) * w, y1 = (box[1] / 1000) * h;
        const x2 = (box[2] / 1000) * w, y2 = (box[3] / 1000) * h;
        ctx2d.strokeStyle = info.color;
        ctx2d.lineWidth = 2.5;
        ctx2d.strokeRect(x1, y1, x2 - x1, y2 - y1);
        ctx2d.fillStyle = info.color;
        const label = `[${slot}]`;
        ctx2d.font = 'bold 13px Consolas, monospace';
        const tw = ctx2d.measureText(label).width + 10;
        const ly = Math.max(18, y1);
        ctx2d.fillRect(x1, ly - 18, tw, 18);
        ctx2d.fillStyle = '#0a0d14';
        ctx2d.fillText(label, x1 + 5, ly - 5);
      });
      if (isDragging && dragStart && dragCurrent) {
        const info = SLOT_META[activeSlot] || { color: '#ffffff' };
        const x = Math.min(dragStart.x, dragCurrent.x);
        const y = Math.min(dragStart.y, dragCurrent.y);
        const bw = Math.abs(dragCurrent.x - dragStart.x);
        const bh = Math.abs(dragCurrent.y - dragStart.y);
        ctx2d.strokeStyle = info.color;
        ctx2d.setLineDash([6, 4]);
        ctx2d.lineWidth = 2;
        ctx2d.strokeRect(x, y, bw, bh);
        ctx2d.setLineDash([]);
      }
    }

    function getCanvasPoint(evt) {
      const rect = roiCanvas.getBoundingClientRect();
      return {
        x: Math.max(0, Math.min(roiCanvas.width, (evt.clientX - rect.left) * (roiCanvas.width / rect.width))),
        y: Math.max(0, Math.min(roiCanvas.height, (evt.clientY - rect.top) * (roiCanvas.height / rect.height)))
      };
    }

    roiCanvas.addEventListener('mousedown', e => {
      if (!calImageObj) return;
      isDragging = true;
      dragStart = getCanvasPoint(e);
      dragCurrent = dragStart;
      drawCanvas();
    });
    roiCanvas.addEventListener('mousemove', e => {
      if (!isDragging) return;
      dragCurrent = getCanvasPoint(e);
      drawCanvas();
    });
    window.addEventListener('mouseup', () => {
      if (!isDragging) return;
      isDragging = false;
      if (dragStart && dragCurrent) {
        const x1 = Math.round((Math.min(dragStart.x, dragCurrent.x) / roiCanvas.width) * 1000);
        const y1 = Math.round((Math.min(dragStart.y, dragCurrent.y) / roiCanvas.height) * 1000);
        const x2 = Math.round((Math.max(dragStart.x, dragCurrent.x) / roiCanvas.width) * 1000);
        const y2 = Math.round((Math.max(dragStart.y, dragCurrent.y) / roiCanvas.height) * 1000);
        if ((x2 - x1) >= 8 && (y2 - y1) >= 8) {
          getCurrentRois()[activeSlot] = [x1, y1, x2, y2];
          renderRoiCoordList();
        }
      }
      dragStart = null;
      dragCurrent = null;
      drawCanvas();
    });

    function loadCalImage(frameId) {
      calFrameId = frameId;
      const img = new Image();
      img.onload = () => {
        calImageObj = img;
        const maxW = 1120;
        const scale = Math.min(1, maxW / img.naturalWidth);
        roiCanvas.width = Math.round(img.naturalWidth * scale);
        roiCanvas.height = Math.round(img.naturalHeight * scale);
        drawCanvas();
      };
      img.src = '/v1/vision/frame/' + encodeURIComponent(frameId) + '?raw=1&v=' + encodeURIComponent(frameId);
    }

    async function loadWowProfile() {
      const res = await fetch('/v1/vision/wow/profile');
      const data = await res.json();
      if (data && data.profile) {
        wowProfile = data.profile;
        document.getElementById('wowProfilePath').textContent = '📄 ' + (data.profile_path || '');
        document.getElementById('wowEnabledChk').checked = Boolean(wowProfile.enabled);
        document.getElementById('wowHudStripChk').checked = Boolean(wowProfile.use_hud_strip);
        document.getElementById('wowFewShotChk').checked = Boolean(wowProfile.use_few_shot);
        document.getElementById('wowMaxFewShot').value = String(wowProfile.max_few_shot ?? 2);
        renderCharList();
        renderRoiCoordList();
        drawCanvas();
      }
    }

    calVersionSelect.onchange = () => { renderRoiCoordList(); drawCanvas(); };
    document.getElementById('addCharBtn').onclick = () => {
      const name = document.getElementById('newCharName').value.trim();
      if (!name) return;
      wowProfile.characters = wowProfile.characters || [];
      wowProfile.characters.push({
        name,
        class: document.getElementById('newCharClass').value.trim(),
        role: document.getElementById('newCharRole').value.trim(),
        version: document.getElementById('newCharVer').value
      });
      document.getElementById('newCharName').value = '';
      document.getElementById('newCharClass').value = '';
      document.getElementById('newCharRole').value = '';
      renderCharList();
    };
    document.getElementById('clearAllRoisBtn').onclick = () => {
      wowProfile.rois[calVersionSelect.value || 'forever'] = {};
      renderRoiCoordList();
      drawCanvas();
    };

    async function saveWowProfile() {
      wowProfile.enabled = document.getElementById('wowEnabledChk').checked;
      wowProfile.use_hud_strip = document.getElementById('wowHudStripChk').checked;
      wowProfile.use_few_shot = document.getElementById('wowFewShotChk').checked;
      wowProfile.max_few_shot = Math.max(0, Math.min(3, parseInt(document.getElementById('wowMaxFewShot').value, 10) || 0));
      const res = await fetch('/v1/vision/wow/profile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(wowProfile)
      });
      const data = await res.json();
      const msg = document.getElementById('calStatusMsg');
      if (data.ok) {
        wowProfile = data.profile;
        renderCharList();
        renderRoiCoordList();
        msg.textContent = '✅ 已儲存並熱生效！（' + new Date().toLocaleTimeString() + '）';
      } else {
        msg.textContent = '⚠️ 儲存失敗：' + (data.error || 'unknown');
      }
    }
    document.getElementById('saveWowProfileBtn').onclick = saveWowProfile;

    async function captureCalibrationFrame(delaySec) {
      const msg = document.getElementById('calStatusMsg');
      if (delaySec > 0) {
        for (let i = delaySec; i > 0; i--) {
          msg.textContent = `⏱️ ${i} 秒後擷取畫面，請立即切換至 WoW 視窗...`;
          await new Promise(r => setTimeout(r, 1000));
        }
      }
      msg.textContent = '📸 正在擷取畫面...';
      const res = await fetch('/v1/vision/wow/capture-cal', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
      });
      const data = await res.json();
      if (!data.ok) {
        msg.textContent = '⚠️ 擷取失敗：' + (data.error || data.reason || 'unknown');
        return;
      }
      if (data.wow_version) {
        calVersionSelect.value = data.wow_version;
        renderRoiCoordList();
      }
      loadCalImage(data.frame_id);
      const b = data.bridge_info;
      const bd = data.bridge_diag;
      const bridgeNote = (b && b.ok)
        ? ` ｜ 🔌 GeminiPetBridge 已連線（${b.zone_name || '-'} · ${b.group_count}人 · HP ${b.player?.hp_pct ?? '?'}%）`
        : (bd ? ` ｜ ⚠️ Bridge 未命中 (${bd.stage_failed || 'unknown'})` : '');
      msg.textContent = `✅ 已擷取 (${data.width}x${data.height})：${data.app_title || '前景視窗'}${bridgeNote}`;
    }
    document.getElementById('calDelayCapBtn').onclick = () => captureCalibrationFrame(3);
    document.getElementById('calNowCapBtn').onclick = () => captureCalibrationFrame(0);
    document.getElementById('calLoadLatestBtn').onclick = () => {
      const found = latestLogs.find(it => it.frame_id && it.wow_version) || latestLogs.find(it => it.frame_id);
      const msg = document.getElementById('calStatusMsg');
      if (!found) {
        msg.textContent = '⚠️ 暫無快取幀，請先按「3 秒後擷取 WoW 畫面」。';
        return;
      }
      if (found.wow_version) {
        calVersionSelect.value = found.wow_version;
        renderRoiCoordList();
      }
      loadCalImage(found.frame_id);
      msg.textContent = '✅ 已載入最新快取幀：' + (found.app_title || found.frame_id);
    };
    document.getElementById('calPreviewCompositeBtn').onclick = async () => {
      const msg = document.getElementById('calStatusMsg');
      if (!calFrameId) { msg.textContent = '⚠️ 請先擷取或載入一張畫面'; return; }
      const res = await fetch('/v1/vision/wow/preview-composite', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          frame_id: calFrameId,
          rois: getCurrentRois(),
          use_hud_strip: document.getElementById('wowHudStripChk').checked
        })
      });
      const data = await res.json();
      if (!data.ok) { msg.textContent = '⚠️ 預覽失敗：' + (data.error || 'unknown'); return; }
      document.getElementById('compositePreviewImg').src = 'data:image/jpeg;base64,' + data.image_base64;
      const statsEl = document.getElementById('compositePreviewStats');
      const parts = [];
      if (data.bridge_info && data.bridge_info.ok) {
        const b = data.bridge_info;
        const bp = b.player || {};
        const bt = b.target || {};
        const bpet = b.pet || {};
        const modeZh = b.group_count <= 1 ? '單人' : (b.group_count <= 5 ? '隊伍' : '團隊');
        const specBits = [bp.class_zh, bp.spec_name].filter(Boolean).join('·');
        const roleTag = (specBits || bp.role_zh) ? `(${specBits}${bp.role_zh ? '/' + bp.role_zh : ''})` : '';
        let aggroTag = '';
        if (bt.exists && b.group_count >= 2 && b.in_combat) {
          if (bp.role === 'tank') {
            aggroTag = bt.tank_lost_aggro ? ' ⚠️甩仇恨/隊友OT' : (bt.targeting_player ? ' 🛡️扛怪中' : '');
          } else if (bt.targeting_player) {
            aggroTag = ' ⚠️OT警告';
          }
        }
        const tgtTxt = bt.exists ? ` ｜ 目標:${bt.name || bt.kind}(${bt.hp_pct}%)${aggroTag}` : '';
        const petTxt = bpet.present ? ` ｜ 寵物:${bpet.hp_pct}%` : '';
        parts.push(`🔌 GeminiPetBridge 官方API直連（零誤差）：${b.zone_name || '-'} · ${modeZh}(${b.group_count}人) ｜ ${bp.name || '主人'}${roleTag} HP ${bp.hp_pct}% · ${bp.resource_label_zh || '資源'} ${bp.resource_pct}%${bp.resource_value ? '(' + bp.resource_value + ')' : ''}${petTxt}${tgtTxt}`);
      } else {
        if (data.bridge_diag) {
          parts.push(`⚠️ Bridge 診斷：${JSON.stringify(data.bridge_diag)}`);
        }
        if (data.party_count != null && data.party_count >= 0) {
          const modeZh = data.party_count <= 1 ? '單人' : (data.party_count <= 5 ? '隊伍' : '團隊');
          const gridStr = (data.party_cols && data.party_rows) ? ` · ${data.party_cols}欄×${data.party_rows}列` : '';
          parts.push(`👥 [PARTY] OpenCV 色塊偵測：${data.party_count} 人 (${modeZh}${gridStr} · 信心度 ${data.party_confidence})`);
        }
      }
      if (!data.bridge_info && data.resource_info && data.resource_info.pct != null && data.resource_info.pct >= 0) {
        parts.push(`💧 [RESOURCE] 純本機 CV+OCR（不佔拼圖）：${data.resource_info.display}`);
      }
      const partyWrap = document.getElementById('partyDebugWrap');
      if (data.party_debug_base64) {
        document.getElementById('partyDebugImg').src = 'data:image/jpeg;base64,' + data.party_debug_base64;
        partyWrap.style.display = 'block';
      } else {
        partyWrap.style.display = 'none';
      }
      const previewOcr = data.ocr_texts && typeof data.ocr_texts === 'object'
        ? Object.entries(data.ocr_texts).filter(([_, v]) => v)
        : [];
      if (previewOcr.length) {
        parts.push(`🔤 4K 無損 OCR (${data.ocr_ms || 0}ms)：` + previewOcr.map(([k, v]) => `[${k}] ${v}`).join(' ｜ '));
      }
      if (parts.length) {
        statsEl.textContent = parts.join('\n');
        statsEl.style.whiteSpace = 'pre-line';
        statsEl.style.display = 'block';
      } else {
        statsEl.style.display = 'none';
      }
      document.getElementById('compositePreviewWrap').style.display = 'block';
      msg.textContent = `✅ 預覽已更新（合成解析度 ${data.width}x${data.height}）`;
    };

    // ==================== Correction Modal & Samples ====================
    const correctModal = document.getElementById('correctModal');
    window.openCorrectModal = (logIdx) => {
      const it = latestLogs[logIdx];
      if (!it || !it.frame_id) return;
      modalFrameId = it.frame_id;
      const ws = it.wow_state || {};
      const ps = ws.player_self || {};
      const te = ws.target_entity || {};
      document.getElementById('modalFrameImg').src = '/v1/vision/frame/' + encodeURIComponent(it.frame_id) + '?v=' + encodeURIComponent(it.frame_id);
      document.getElementById('modalFrameMeta').textContent = `Frame ID: ${it.frame_id} | App: ${it.app_title || ''}`;
      document.getElementById('mWowVer').value = it.wow_version === 'retail' ? 'retail' : 'forever';
      document.getElementById('mSceneMode').value = ws.scene_mode || 'combat';
      document.getElementById('mZoneName').value = ws.zone_name || '';
      document.getElementById('mGroupMode').value = ws.group_mode || 'unknown';
      document.getElementById('mPlayerName').value = ps.name || '';
      document.getElementById('mPlayerStatus').value = ps.status || 'normal';
      document.getElementById('mPlayerHp').value = ps.hp_pct != null ? ps.hp_pct : -1;
      document.getElementById('mPlayerRes').value = ps.resource_pct != null ? ps.resource_pct : -1;
      document.getElementById('mTargetName').value = te.name || '';
      document.getElementById('mTargetKind').value = te.kind || 'none';
      document.getElementById('mTargetHp').value = te.hp_pct != null ? te.hp_pct : -1;
      document.getElementById('mMoodHint').value = ws.mood_hint || it.mood_hint || 'thinking';
      document.getElementById('mHighlight').value = ws.highlight_event || '';
      document.getElementById('mSummary').value = ws.summary || it.summary || '';
      document.getElementById('mPinned').checked = true;
      document.getElementById('modalSaveMsg').textContent = '';
      openModal(correctModal, document.getElementById('closeModalBtn'));
    };
    document.getElementById('closeModalBtn').onclick = () => closeModal(correctModal);

    document.getElementById('saveSampleBtn').onclick = async () => {
      if (!modalFrameId) return;
      const msg = document.getElementById('modalSaveMsg');
      msg.textContent = '儲存中...';
      const payload = {
        frame_id: modalFrameId,
        wow_version: document.getElementById('mWowVer').value,
        pinned: document.getElementById('mPinned').checked,
        ground_truth: {
          scene_mode: document.getElementById('mSceneMode').value,
          zone_name: document.getElementById('mZoneName').value.trim(),
          group_mode: document.getElementById('mGroupMode').value,
          player_self: {
            name: document.getElementById('mPlayerName').value.trim(),
            hp_pct: parseInt(document.getElementById('mPlayerHp').value, 10),
            resource_pct: parseInt(document.getElementById('mPlayerRes').value, 10),
            status: document.getElementById('mPlayerStatus').value
          },
          target_entity: {
            name: document.getElementById('mTargetName').value.trim(),
            kind: document.getElementById('mTargetKind').value,
            hp_pct: parseInt(document.getElementById('mTargetHp').value, 10)
          },
          highlight_event: document.getElementById('mHighlight').value.trim(),
          summary: document.getElementById('mSummary').value.trim(),
          mood_hint: document.getElementById('mMoodHint').value
        }
      };
      const res = await fetch('/v1/vision/wow/samples', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (data.ok) {
        msg.textContent = '✅ 已存入標準範例庫並同步更新 LoRA JSONL！';
        setTimeout(() => { closeModal(correctModal); loadSamples(); }, 650);
      } else {
        msg.textContent = '⚠️ 儲存失敗：' + (data.error || 'unknown');
      }
    };

    window.sendFrameToTeacher = async (idx) => {
      const it = latestLogs[idx];
      if (!it || !it.frame_id) return;
      const manualHint = await openTeacherHintModal({
        title: '🤖 送交 Gemini 4 Teacher 標註',
        desc: '可選填「人工補充提示」提供予 Teacher（例如：目前操作角色為殘虹，正於幻境戰鬥中；留空可直接送出）。',
        placeholder: '人工補充提示（可留空）',
      });
      if (manualHint === null) return;
      const gid = it.wow_version
        ? ('wow-' + it.wow_version)
        : ((it.game_atlas && it.game_atlas.game_id) || 'general');
      const gname = it.wow_version
        ? ('魔獸世界 (' + it.wow_version + ')')
        : ((it.game_atlas && it.game_atlas.display_name) || it.hint_matched || it.app_title || gid);
      const res = await fetch('/v1/vision/samples/teacher-now', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          frame_id: it.frame_id,
          game_id: gid,
          game_name: gname,
          ground_truth_hints: (it.visible_evidence || []).join(' ｜ '),
          student_draft: it.summary || '',
          manual_hint: manualHint.trim(),
        }),
      });
      const data = await res.json();
      if (data.ok) {
        showToast('✅ 已排入雲端 Gemini 4 Teacher 標註！完成後將自動入庫或顯示於「📚 範例庫與飛輪」分頁。', 'ok');
      } else {
        showToast('⚠️ 排入失敗：' + (data.error || 'unknown'), 'error');
      }
    };

    window.relabelWithTeacher = async (targetId, isDraft) => {
      const manualHint = await openTeacherHintModal({
        title: '🤖 Teacher 人工補充重標',
        desc: '請輸入「人工補充提示」後交由 Teacher 重新標註（例如：目前操作角色為殘虹，處於戰鬥中而非待機）。',
        placeholder: '輸入人工補充提示（可留空）',
      });
      if (manualHint === null) return;
      const res = await fetch('/v1/vision/samples/relabel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: targetId,
          is_draft: Boolean(isDraft),
          manual_hint: manualHint.trim(),
        }),
      });
      const data = await res.json();
      if (data.ok) {
        const msg = document.getElementById('flywheelMsg');
        const okTxt = '🔁 已排入 Teacher 人工補充重標（' + (data.thinking_level || 'MEDIUM') + '），完成後會自動更新！';
        if (msg) msg.textContent = okTxt;
        showToast(okTxt, 'ok');
        loadSamples(false);
      } else {
        showToast('⚠️ 排入重標失敗：' + (data.error || 'unknown'), 'error');
      }
    };

    async function loadSamples(syncInputs = true) {
      const filterEl = document.getElementById('samplesGameFilter');
      const selectedGame = filterEl ? filterEl.value : 'all';
      const res = await fetch('/v1/vision/samples?game_id=' + encodeURIComponent(selectedGame));
      const data = await res.json();
      if (!data || !data.ok) return;

      const cfg = data.config || {};
      if (syncInputs) {
        document.getElementById('fwAutoHarvestChk').checked = cfg.auto_harvest_enabled !== false && cfg.auto_teacher_label !== false;
        document.getElementById('fwDynFewShotChk').checked = cfg.use_dynamic_few_shot !== false;
        document.getElementById('fwIntervalSec').value = String(cfg.harvest_interval_sec ?? 45);
        document.getElementById('fwDivTh').value = String(cfg.diversity_sim_threshold ?? 0.88);
        document.getElementById('fwAutoApproveTh').value = String(cfg.auto_approve_threshold ?? 0.90);
        document.getElementById('fwDailyCap').value = String(cfg.daily_teacher_cap ?? 40);
        document.getElementById('fwThinkingLevel').value = String(cfg.teacher_thinking_level || 'MEDIUM').toUpperCase();
        document.getElementById('fwMaxFewShot').value = String(cfg.max_few_shot ?? 1);
      }

      const total = data.total_samples || 0;
      const pct = Math.min(100, Math.round((total / 200) * 100));
      document.getElementById('loraProgressLabel').textContent = `Stage C LoRA 訓練就緒進度：${total} / 200 筆（${pct}%）`;
      document.getElementById('loraProgressBar').style.width = pct + '%';
      const capLabel = cfg.daily_teacher_cap === 0 ? '不限' : String(cfg.daily_teacher_cap ?? 40);
      document.getElementById('flywheelLiveMeta').textContent =
        `今日 Teacher：${data.daily_teacher_used || 0}/${capLabel} ｜ 排隊中：${data.pending_jobs || 0} ｜ 標註中：${data.inflight_jobs || 0}`;
      document.getElementById('samplesMetaLine').textContent =
        `LoRA JSONL（可直接給 LLaMA-Factory / Unsloth 訓練）：${data.dataset_path || ''}`;

      const byGame = data.by_game || {};
      document.getElementById('samplesByGameChips').innerHTML = Object.keys(byGame).length
        ? Object.entries(byGame).map(([g, n]) => `<span class="wchip zone">🎮 ${esc(g)}: ${n} 筆</span>`).join('')
        : '<span class="meta">尚未累積多遊戲樣本</span>';

      // Keep game filter options synced with discovered games
      if (filterEl) {
        const existingOpts = new Set(Array.from(filterEl.options).map(o => o.value));
        for (const g of Object.keys(byGame)) {
          if (!existingOpts.has(g)) {
            const opt = document.createElement('option');
            opt.value = g;
            opt.textContent = g;
            filterEl.appendChild(opt);
          }
        }
      }

      const evs = data.recent_events || [];
      document.getElementById('flywheelEvents').innerHTML = evs.slice(0, 6).map(e =>
        `<div class="meta" style="font-size:11.5px;color:#b8c7ea;">[${esc(e.ts)}] ${esc(e.detail || e.status)}</div>`
      ).join('');

      const drafts = data.drafts || [];
      document.getElementById('draftsCountBadge').textContent = `(${drafts.length})`;
      const dGrid = document.getElementById('draftsGrid');
      const draftsSig = selectedGame + '|' + JSON.stringify(drafts.map(d => [d.id, d.confidence, d.scene_type, d.correction_note, d.ground_truth]));
      if (draftsSig !== lastDraftsRenderSig && !isUserInteractingInside(dGrid)) {
        lastDraftsRenderSig = draftsSig;
        if (!drafts.length) {
          dGrid.innerHTML = '<div class="empty">暫無待審核草稿（信心 ≥ 90% 已自動入庫）。</div>';
        } else {
          dGrid.innerHTML = drafts.map(d => {
            const gt = d.ground_truth || {};
            const confPct = Math.round((d.confidence || 0) * 100);
            const ver = encodeURIComponent(d.ts || d.id);
            return `<div class="sample-card" style="border-color:#6b5c2c;background:rgba(245,196,81,0.05);">
              <div class="row" style="justify-content:space-between;margin:0;">
                <div class="row" style="margin:0;">
                  <span class="badge b-wow">${esc(d.game_name || d.game_id)}</span>
                  <span class="badge b-trigger">${esc(d.scene_type)} · ${confPct}%</span>
                </div>
                <div class="row" style="margin:0;">
                  <button type="button" data-action="relabel-teacher" data-id="${esc(d.id)}" data-is-draft="true" title="輸入人工補充提示，交由 Teacher 重新標註此草稿">🤖 補充重標</button>
                  <button type="button" class="primary" data-action="approve-draft-sample" data-id="${esc(d.id)}">✅ 確認入庫</button>
                  <button type="button" class="danger" data-action="dismiss-draft-sample" data-id="${esc(d.id)}" aria-label="捨棄此草稿">✕</button>
                </div>
              </div>
              <img src="/v1/vision/samples/draft-image/${encodeURIComponent(d.id)}?v=${ver}" alt="${esc((d.game_name || d.game_id || '遊戲') + ' 草稿截圖')}" />
              ${d.correction_note ? `<div class="meta" style="color:#ffd479;">💡 Teacher 修正重點：${esc(d.correction_note)}</div>` : ''}
              <textarea id="draftSum_${esc(d.id)}" aria-label="${esc((d.game_name || d.game_id || '草稿') + ' 摘要')}" rows="2" style="width:100%;background:#0b0e19;color:#eef2ff;border:1px solid #2b3452;border-radius:6px;padding:6px;font-size:12px;">${esc(gt.summary || '')}</textarea>
              <pre class="sample-json" style="max-height:110px;">${esc(JSON.stringify(gt, null, 2))}</pre>
            </div>`;
          }).join('');
        }
      }

      const list = data.samples || [];
      const grid = document.getElementById('sampleGrid');
      const samplesSig = selectedGame + '|' + JSON.stringify(list.map(s => [s.id, s.pinned, s.note, s.ts, s.scene_type, s.source, s.ground_truth]));
      if (samplesSig === lastSamplesRenderSig || isUserInteractingInside(grid)) {
        return;
      }
      lastSamplesRenderSig = samplesSig;
      if (!list.length) {
        grid.innerHTML = '<div class="empty">此篩選條件下暫無標準範例。正常遊玩《異環》或 WoW 即可自動採樣並標註入庫。</div>';
        return;
      }
      grid.innerHTML = list.map(s => `<div class="sample-card">
        <div class="row" style="justify-content:space-between;margin:0;">
          <div class="row" style="margin:0;">
            <span class="badge b-wow">${esc(s.game_name || s.game_id)}</span>
            <span class="badge b-quiet">${esc(s.scene_type || 'other')} · ${esc(s.source || 'manual')}</span>
            ${s.thinking_level ? `<span class="badge b-trigger">🧠 ${esc(s.thinking_level)}${s.teacher_ms ? ' ' + esc(s.teacher_ms) + 'ms' : ''}</span>` : ''}
            ${s.pinned ? '<span class="badge b-ok">📌 Few-Shot 優先</span>' : ''}
            <span class="meta">${esc(s.ts)}</span>
          </div>
          <div class="row" style="margin:0;">
            <button type="button" data-action="relabel-teacher" data-id="${esc(s.id)}" data-is-draft="false" title="輸入人工補充提示，交由 Teacher 重新標註並覆寫此範例">🤖 補充重標</button>
            <button type="button" data-action="compare-thinking-sample" data-id="${esc(s.id)}" title="以同一張圖片比較 LOW / MEDIUM / HIGH 思考深度的標註品質與速度">🔬 對比思考</button>
            <button type="button" data-action="toggle-pin-sample" data-id="${esc(s.id)}" data-pinned="${s.pinned ? 'false' : 'true'}">${s.pinned ? '取消釘選' : '📌 釘選'}</button>
            <button type="button" class="danger" data-action="delete-sample" data-id="${esc(s.id)}" aria-label="刪除此範例">🗑️</button>
          </div>
        </div>
        <img src="/v1/vision/samples/image/${encodeURIComponent(s.id)}?v=${encodeURIComponent(s.ts || s.id)}" alt="${esc((s.game_name || s.game_id || '遊戲') + ' 範例截圖')}" />
        ${s.note ? `<div class="meta" style="color:#9de8ff;">📝 ${esc(s.note)}</div>` : ''}
        <pre class="sample-json">${esc(JSON.stringify(s.ground_truth, null, 2))}</pre>
      </div>`).join('');
    }
    let activeCompareId = '';
    let comparePollTimer = null;
    function renderCompareSession(sess) {
      const panel = document.getElementById('thinkingComparePanel');
      const meta = document.getElementById('thinkingCompareMeta');
      const cGrid = document.getElementById('thinkingCompareGrid');
      if (!sess || !panel || !cGrid) return;
      panel.style.display = 'block';
      meta.textContent = `樣本：${sess.game_name || sess.game_id} / ${sess.sample_id}（建立於 ${sess.created_at}）`;
      const levels = ['LOW', 'MEDIUM', 'HIGH'];
      let allFinished = true;
      cGrid.innerHTML = levels.map(lvl => {
        const r = (sess.results && sess.results[lvl]) || { status: 'queued' };
        if (r.status === 'queued') {
          allFinished = false;
          return `<div class="card" style="padding:10px;">
            <div class="row" style="justify-content:space-between;"><strong>🧠 ${lvl}</strong><span class="badge b-trigger">⏳ 標註中...</span></div>
            <div class="meta">等待桌寵送出雲端並回傳結果（需保持桌寵開啟）...</div>
          </div>`;
        }
        if (r.status === 'error') {
          return `<div class="card" style="padding:10px;border-color:#ff7675;">
            <div class="row" style="justify-content:space-between;"><strong>🧠 ${lvl}</strong><span class="badge b-blocked">失敗</span></div>
            <div class="meta" style="color:#ff9c9c;">${esc(r.error || 'unknown')}</div>
          </div>`;
        }
        const confPct = Math.round((r.confidence || 0) * 100);
        const lbl = r.label || {};
        return `<div class="card" style="padding:10px;">
          <div class="row" style="justify-content:space-between;">
            <strong>🧠 ${lvl}</strong>
            <span class="badge b-ok">${confPct}% · ${esc(r.elapsed_ms || 0)}ms</span>
          </div>
          <div class="meta" style="margin:4px 0;">模型：${esc(r.model_used || '-')} ｜ 場景：${esc(r.scene_type || '-')}</div>
          <div class="summary" style="font-size:12.5px;">${esc(lbl.summary || '')}</div>
          ${lbl.visual_scene ? `<div class="ev" style="font-size:11.5px;">👁️ ${esc(lbl.visual_scene)}</div>` : ''}
          ${r.correction_note ? `<div class="meta" style="color:#ffd479;margin-bottom:4px;">💡 ${esc(r.correction_note)}</div>` : ''}
          <pre class="sample-json" style="max-height:170px;">${esc(JSON.stringify(lbl, null, 2))}</pre>
        </div>`;
      }).join('');
      if (allFinished && comparePollTimer) {
        clearInterval(comparePollTimer);
        comparePollTimer = null;
      }
    }
    window.compareThinkingSample = async (id) => {
      const msg = document.getElementById('flywheelMsg');
      msg.textContent = '🔬 正在排入 LOW / MEDIUM / HIGH 三組思考深度對比（需部署最新 BFF 並保持桌寵開啟）...';
      const res = await fetch('/v1/vision/samples/compare-thinking', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sample_id: id })
      });
      const data = await res.json();
      if (!data.ok) {
        msg.textContent = '⚠️ 對比排入失敗：' + (data.error || 'unknown');
        return;
      }
      activeCompareId = data.compare_id;
      renderCompareSession(data.session);
      document.getElementById('thinkingComparePanel').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      if (comparePollTimer) clearInterval(comparePollTimer);
      comparePollTimer = setInterval(async () => {
        if (document.hidden || !activeCompareId) return;
        const sr = await fetch('/v1/vision/samples/compare-status?compare_id=' + encodeURIComponent(activeCompareId));
        const sd = await sr.json();
        if (sd && sd.ok && sd.session) renderCompareSession(sd.session);
      }, 2000);
    };
    window.approveDraftSample = async (id) => {
      const sumEl = document.getElementById('draftSum_' + id);
      await fetch('/v1/vision/samples/drafts/approve', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ draft_id: id, overrides: { summary: sumEl ? sumEl.value.trim() : undefined } })
      });
      loadSamples(false);
    };
    window.dismissDraftSample = async (id) => {
      await fetch('/v1/vision/samples/drafts/dismiss', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ draft_id: id })
      });
      loadSamples(false);
    };
    window.togglePinSample = async (id, pinned) => {
      await fetch('/v1/vision/samples/pin', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id, pinned })
      });
      loadSamples(false);
    };
    window.deleteSample = async (id) => {
      await fetch('/v1/vision/samples/delete', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id })
      });
      loadSamples(false);
    };

    document.getElementById('samplesGameFilter').onchange = () => {
      lastDraftsRenderSig = '';
      lastSamplesRenderSig = '';
      loadSamples(false);
    };
    document.getElementById('saveFlywheelCfgBtn').onclick = async () => {
      const on = document.getElementById('fwAutoHarvestChk').checked;
      const cap = parseInt(document.getElementById('fwDailyCap').value, 10);
      const res = await fetch('/v1/vision/samples/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          auto_harvest_enabled: on,
          auto_teacher_label: on,
          use_dynamic_few_shot: document.getElementById('fwDynFewShotChk').checked,
          harvest_interval_sec: parseInt(document.getElementById('fwIntervalSec').value, 10) || 45,
          diversity_sim_threshold: parseFloat(document.getElementById('fwDivTh').value) || 0.88,
          auto_approve_threshold: parseFloat(document.getElementById('fwAutoApproveTh').value) || 0.90,
          daily_teacher_cap: Number.isFinite(cap) && cap >= 0 ? cap : 40,
          teacher_thinking_level: document.getElementById('fwThinkingLevel').value || 'MEDIUM',
          max_few_shot: parseInt(document.getElementById('fwMaxFewShot').value, 10) || 0,
        }),
      });
      const data = await res.json();
      document.getElementById('flywheelMsg').textContent = data.ok ? '✅ 已儲存多遊戲訓練飛輪設定！' : '⚠️ 儲存失敗';
      loadSamples(true);
    };

    // ---------- GEMINIPETBRIDGE LIVE DETECTOR ----------
    function renderBridgeTelemetry(data) {
      const badge = document.getElementById('bridgeLiveBadge');
      const chips = document.getElementById('bridgeLiveChips');
      const rawEl = document.getElementById('bridgeRawJson');
      if (!data) return;
      rawEl.textContent = JSON.stringify(data, null, 2);
      const t = data.telemetry;
      if (data.bridge_active && t && t.ok) {
        badge.className = 'badge b-ok';
        badge.textContent = `🟢 已連線 v${t.protocol_version || '?'} · HB #${t.heartbeat ?? 0}`;
      } else if (t && t.ok) {
        badge.className = 'badge b-trigger';
        badge.textContent = `🟡 快取資料 (${data.age_sec ?? '?'}s 前)`;
      } else {
        badge.className = 'badge b-blocked';
        const failStage = data.diag && data.diag.stage_failed ? ` · ${data.diag.stage_failed}` : '';
        badge.textContent = `🔴 未偵測到${failStage}`;
      }
      if (t && t.ok) {
        const p = t.player || {};
        const pet = t.pet || {};
        const tgt = t.target || {};
        const modeZh = t.group_count <= 1 ? '單人' : (t.group_count <= 5 ? '隊伍' : '團隊');
        const roleIcon = p.role === 'tank' ? '🛡️' : (p.role === 'healer' ? '💚' : '⚔️');
        const specTxt = [p.class_zh, p.spec_name].filter(Boolean).join('·');
        const rolePart = (specTxt || p.role_zh) ? `${roleIcon} 專精：${esc(specTxt || '-')}${p.role_zh ? ' (' + esc(p.role_zh) + ')' : ''}` : '';
        const list = [
          `<span>🗺️ 地區：${esc(t.zone_name || '(無)')}</span>`,
          `<span>👥 隊伍：${t.group_count}人 (${modeZh})</span>`,
          `<span>🧙 主人：${esc(p.name || '-')} Lv.${p.level ?? '?'} ｜ HP ${p.hp_pct ?? '?'}%</span>`,
        ];
        if (rolePart) list.push(`<span>${rolePart}</span>`);
        list.push(
          `<span>💧 ${esc(p.resource_label_zh || '資源')}：${p.resource_pct ?? '?'}%${p.resource_value ? ' (' + esc(p.resource_value) + ')' : ''}</span>`,
          `<span>⚔️ 戰鬥：${t.in_combat ? '戰鬥中' : '非戰鬥'}</span>`
        );
        if (pet.present) list.push(`<span>🐾 寵物：HP ${pet.hp_pct ?? '?'}% (${esc(pet.status || '-')})</span>`);
        if (tgt.exists) {
          let aggroBadge = '';
          if (t.group_count >= 2 && t.in_combat) {
            if (p.role === 'tank') {
              aggroBadge = tgt.tank_lost_aggro ? ' ⚠️甩仇恨/隊友OT' : (tgt.targeting_player ? ' 🛡️主坦扛怪穩' : '');
            } else if (tgt.targeting_player) {
              aggroBadge = ' ⚠️OT警告';
            }
          }
          list.push(`<span>🎯 目標：${esc(tgt.name || tgt.kind || '-')} (${tgt.hp_pct ?? '?'}%)${tgt.target_of_target ? ' → ' + esc(tgt.target_of_target) : ''}${aggroBadge}</span>`);
        }
        if (t.used_statusbar_fallback) list.push(`<span>🛡️ Secret-Value 原生血條解碼</span>`);
        if (t.mplus && t.mplus.active && t.mplus.level > 0) {
          const dPart = t.mplus.deaths > 0 ? ` · 死亡 ${t.mplus.deaths}` : '';
          list.push(`<span style="color:#ffd479;font-weight:600;">🔑 M+${esc(t.mplus.level)} ｜ ${esc(t.mplus.timer_display || '')}${dPart}</span>`);
        }
        if (t.loot_label_zh) list.push(`<span>🎁 掉落：${esc(t.loot_label_zh)}</span>`);
        chips.innerHTML = list.join('');
      } else {
        chips.innerHTML = `<span style="color:#ffd4d4;">${esc(data.note || '尚未讀到 GeminiPetBridge 數據')}</span>`;
      }
    }

    async function fetchBridgeTelemetry(forceRefresh) {
      try {
        const res = await fetch('/v1/vision/wow/telemetry' + (forceRefresh ? '?refresh=1' : ''));
        const data = await res.json();
        renderBridgeTelemetry(data);
        return data;
      } catch (err) {
        document.getElementById('bridgeTestStatusMsg').textContent = '⚠️ 請求失敗：' + err;
        return null;
      }
    }

    document.getElementById('bridgePollNowBtn').onclick = async () => {
      const msg = document.getElementById('bridgeTestStatusMsg');
      msg.textContent = '🔄 讀取中...';
      const data = await fetchBridgeTelemetry(false);
      msg.textContent = data && data.bridge_active
        ? '✅ 已即時讀到 GeminiPetBridge 數據！（' + new Date().toLocaleTimeString() + '）'
        : ('ℹ️ ' + ((data && data.note) || '完成'));
    };

    document.getElementById('bridgeDelayTestBtn').onclick = async () => {
      const msg = document.getElementById('bridgeTestStatusMsg');
      for (let i = 3; i > 0; i--) {
        msg.textContent = `⏱️ ${i} 秒後即時讀取左上角像素橋接，請立即 Alt+Tab 切換至 WoW...`;
        await new Promise(r => setTimeout(r, 1000));
      }
      msg.textContent = '🔌 正在解碼 WoW 畫面...';
      const data = await fetchBridgeTelemetry(true);
      if (data && data.bridge_active) {
        msg.textContent = '✅ 檢測成功！GeminiPetBridge 官方 API 直連正常！（' + new Date().toLocaleTimeString() + '）';
      } else {
        const stage = data && data.diag && data.diag.stage_failed ? ` (${data.diag.stage_failed})` : '';
        msg.textContent = `⚠️ 未命中${stage}：${(data && data.note) || '請確認 WoW 為前景並已啟用插件'}`;
      }
    };

    document.getElementById('refreshBtn').onclick = () => {
      lastLogsRenderSig = '';
      lastDraftsRenderSig = '';
      lastSamplesRenderSig = '';
      lastAtlasCandsRenderSig = '';
      lastPreviewLogKey = '';
      latestPreviewVer += 1;
      atlasCacheVer += 1;
      if (previewChk.checked) previewImg.src = '/v1/vision/latest-frame?v=' + latestPreviewVer;
      loadLogs();
    };
    document.getElementById('clearBtn').onclick = async () => { await fetch('/v1/vision/logs/clear', { method: 'POST' }); lastLogsRenderSig = ''; loadLogs(); };
    document.getElementById('reloadSamplesBtn').onclick = () => { lastDraftsRenderSig = ''; lastSamplesRenderSig = ''; loadSamples(true); };

    // ==================== Game Visual Atlas (Stage A) ====================
    const ATLAS_SLOT_META = {
      ACTIVE_CHAR: { zh: '目前操作角色頭像', color: '#50e678', mode: 'atlas' },
      SQUAD_1:     { zh: '隊伍格 1', color: '#4bd7f5', mode: 'atlas' },
      SQUAD_2:     { zh: '隊伍格 2', color: '#4b9bff', mode: 'atlas' },
      SQUAD_3:     { zh: '隊伍格 3', color: '#9b7bff', mode: 'atlas' },
      SQUAD_4:     { zh: '隊伍格 4', color: '#c882eb', mode: 'atlas' },
      BOSS:        { zh: 'Boss 血條區(支援1~4隻)', color: '#ff5f5f', mode: 'atlas+ocr' },
      BOSS_2:      { zh: 'Boss 2 獨立血條(選填)', color: '#ff7b54', mode: 'atlas+ocr' },
      BOSS_3:      { zh: 'Boss 3 獨立血條(選填)', color: '#ff9654', mode: 'atlas+ocr' },
      BOSS_4:      { zh: 'Boss 4 獨立血條(選填)', color: '#ffb254', mode: 'atlas+ocr' },
      ZONE:        { zh: '區域/任務文字', color: '#ffaf46', mode: 'ocr' },
      DIALOG:      { zh: '對話角色/台詞', color: '#f5eb46', mode: 'ocr' },
      CROP_ONLY:   { zh: '✂️ 自由框選截圖存圖鑑（不改ROI）', color: '#ff82c4', mode: 'crop' }
    };

    let atlasProfiles = [];
    let currentAtlasProfile = null;
    let atlasActiveSlot = 'ACTIVE_CHAR';
    let atlasFrameId = '';
    let atlasImgObj = null;
    let atlasDragging = false;
    let atlasDragStart = null;
    let atlasDragCurrent = null;
    let atlasCustomCropBox = null;

    function getAtlasCropTargetBox() {
      if (atlasActiveSlot === 'CROP_ONLY') return atlasCustomCropBox;
      if (currentAtlasProfile && currentAtlasProfile.rois && currentAtlasProfile.rois[atlasActiveSlot]) {
        return currentAtlasProfile.rois[atlasActiveSlot];
      }
      return atlasCustomCropBox;
    }

    function updateAtlasCropBoxLabel() {
      const el = document.getElementById('atlasCropBoxInfo');
      if (!el) return;
      const box = getAtlasCropTargetBox();
      if (!atlasFrameId) {
        el.textContent = '尚未擷取遊戲畫面（請先點上方「⏱️ 3 秒後擷取」或「📸 立即擷取」）。';
      } else if (!box) {
        el.textContent = `已擷取畫面，請於截圖上拖曳框選「${(ATLAS_SLOT_META[atlasActiveSlot] || {}).zh || atlasActiveSlot}」。`;
      } else {
        const srcName = atlasActiveSlot === 'CROP_ONLY' ? '自由框選' : `ROI [${atlasActiveSlot}]`;
        el.textContent = `✅ 準備裁切來源：${srcName} · 座標 [${box.join(', ')}]（填好名稱按「📥 裁切並存入圖鑑」）`;
      }
    }

    function renderAtlasSlotButtons() {
      const wrap = document.getElementById('atlasSlotBtns');
      if (!wrap) return;
      const rois = (currentAtlasProfile && currentAtlasProfile.rois) || {};
      wrap.innerHTML = Object.entries(ATLAS_SLOT_META).map(([slot, m]) => {
        const has = slot !== 'CROP_ONLY' && Boolean(rois[slot]);
        const isAct = slot === atlasActiveSlot;
        return `<button type="button" class="slot-btn ${isAct ? 'active' : ''} ${has ? 'has-box' : ''}" data-aslot="${slot}" style="border-left:4px solid ${m.color};">${esc(slot)} · ${esc(m.zh)}${has ? ' ✓' : ''}</button>`;
      }).join('');
      wrap.querySelectorAll('.slot-btn').forEach(b => {
        b.onclick = () => {
          atlasActiveSlot = b.dataset.aslot;
          renderAtlasSlotButtons();
          drawAtlasCanvas();
          updateAtlasCropBoxLabel();
        };
      });
      const hint = document.getElementById('atlasActiveSlotHint');
      if (hint) {
        const m = ATLAS_SLOT_META[atlasActiveSlot] || { zh: atlasActiveSlot, mode: 'atlas' };
        hint.textContent = atlasActiveSlot === 'CROP_ONLY'
          ? '自由框選模式：於截圖上拖曳框選任何角色／怪物／物件區域，即可直接存入圖鑑（不會改動現有 ROI）。'
          : `目前校準槽位：[${atlasActiveSlot}] ${m.zh}（模式：${m.mode}）— 拖曳截圖即可框選。`;
      }
    }

    function drawAtlasCanvas() {
      const canvas = document.getElementById('atlasCanvas');
      if (!canvas) return;
      const c = canvas.getContext('2d');
      c.clearRect(0, 0, canvas.width, canvas.height);
      if (atlasImgObj) {
        c.drawImage(atlasImgObj, 0, 0, canvas.width, canvas.height);
      } else {
        c.fillStyle = '#0a0d16';
        c.fillRect(0, 0, canvas.width, canvas.height);
        c.fillStyle = '#7c8aa6';
        c.font = '15px sans-serif';
        c.fillText('請先點擊上方「⏱️ 3 秒後擷取（切入遊戲用）」或「📸 立即擷取」', 170, canvas.height / 2);
      }

      const rois = (currentAtlasProfile && currentAtlasProfile.rois) || {};
      for (const [slot, box] of Object.entries(rois)) {
        if (!Array.isArray(box) || box.length !== 4) continue;
        const m = ATLAS_SLOT_META[slot] || { color: '#7c6ff7', zh: slot };
        const x1 = box[0] * canvas.width / 1000;
        const y1 = box[1] * canvas.height / 1000;
        const w = (box[2] - box[0]) * canvas.width / 1000;
        const h = (box[3] - box[1]) * canvas.height / 1000;
        c.strokeStyle = m.color;
        c.lineWidth = slot === atlasActiveSlot ? 3 : 2;
        c.strokeRect(x1, y1, w, h);
        c.fillStyle = m.color;
        c.fillRect(x1, Math.max(0, y1 - 18), Math.max(70, slot.length * 9 + 14), 18);
        c.fillStyle = '#0c0e14';
        c.font = 'bold 12px sans-serif';
        c.fillText(slot, x1 + 5, Math.max(13, y1 - 5));
      }

      if (atlasActiveSlot === 'CROP_ONLY' && atlasCustomCropBox) {
        const b = atlasCustomCropBox;
        const x1 = b[0] * canvas.width / 1000;
        const y1 = b[1] * canvas.height / 1000;
        const w = (b[2] - b[0]) * canvas.width / 1000;
        const h = (b[3] - b[1]) * canvas.height / 1000;
        c.strokeStyle = '#ff82c4';
        c.lineWidth = 2.5;
        c.setLineDash([6, 4]);
        c.strokeRect(x1, y1, w, h);
        c.setLineDash([]);
      }

      if (atlasDragging && atlasDragStart && atlasDragCurrent) {
        const x = Math.min(atlasDragStart.x, atlasDragCurrent.x);
        const y = Math.min(atlasDragStart.y, atlasDragCurrent.y);
        const w = Math.abs(atlasDragCurrent.x - atlasDragStart.x);
        const h = Math.abs(atlasDragCurrent.y - atlasDragStart.y);
        c.strokeStyle = '#ffffff';
        c.lineWidth = 2;
        c.setLineDash([5, 4]);
        c.strokeRect(x, y, w, h);
        c.setLineDash([]);
      }
    }

    function atlasCanvasPos(e) {
      const canvas = document.getElementById('atlasCanvas');
      const r = canvas.getBoundingClientRect();
      return {
        x: Math.max(0, Math.min(canvas.width, (e.clientX - r.left) * (canvas.width / r.width))),
        y: Math.max(0, Math.min(canvas.height, (e.clientY - r.top) * (canvas.height / r.height))),
      };
    }

    const atlasCanvasEl = document.getElementById('atlasCanvas');
    if (atlasCanvasEl) {
      atlasCanvasEl.addEventListener('mousedown', e => {
        if (!atlasImgObj) return;
        atlasDragging = true;
        atlasDragStart = atlasCanvasPos(e);
        atlasDragCurrent = atlasDragStart;
        drawAtlasCanvas();
      });
      atlasCanvasEl.addEventListener('mousemove', e => {
        if (!atlasDragging) return;
        atlasDragCurrent = atlasCanvasPos(e);
        drawAtlasCanvas();
      });
      window.addEventListener('mouseup', () => {
        if (!atlasDragging) return;
        atlasDragging = false;
        if (atlasDragStart && atlasDragCurrent) {
          const x1 = Math.round(Math.min(atlasDragStart.x, atlasDragCurrent.x) * 1000 / atlasCanvasEl.width);
          const y1 = Math.round(Math.min(atlasDragStart.y, atlasDragCurrent.y) * 1000 / atlasCanvasEl.height);
          const x2 = Math.round(Math.max(atlasDragStart.x, atlasDragCurrent.x) * 1000 / atlasCanvasEl.width);
          const y2 = Math.round(Math.max(atlasDragStart.y, atlasDragCurrent.y) * 1000 / atlasCanvasEl.height);
          if (x2 - x1 >= 8 && y2 - y1 >= 8) {
            if (atlasActiveSlot === 'CROP_ONLY') {
              atlasCustomCropBox = [x1, y1, x2, y2];
            } else if (currentAtlasProfile) {
              if (!currentAtlasProfile.rois) currentAtlasProfile.rois = {};
              currentAtlasProfile.rois[atlasActiveSlot] = [x1, y1, x2, y2];
            }
            renderAtlasSlotButtons();
            updateAtlasCropBoxLabel();
          }
        }
        atlasDragStart = null;
        atlasDragCurrent = null;
        drawAtlasCanvas();
      });
    }

    function syncAtlasProfileInputs() {
      const p = currentAtlasProfile;
      if (!p) return;
      document.getElementById('atlasDispName').value = p.display_name || '';
      document.getElementById('atlasProcs').value = (p.match_process || []).join(', ');
      document.getElementById('atlasTitles').value = (p.match_title || []).join(', ');
      document.getElementById('atlasThreshold').value = String(p.match_threshold ?? 0.68);
      document.getElementById('atlasAutoEnrollTh').value = String(p.auto_enroll_threshold ?? 0.85);
      document.getElementById('atlasDailyCap').value = String(p.daily_cloud_cap ?? 150);
      document.getElementById('atlasEnabledChk').checked = p.enabled !== false;
      document.getElementById('atlasAutoLearnChk').checked = p.auto_learn !== false;
      renderAtlasSlotButtons();
      drawAtlasCanvas();
      updateAtlasCropBoxLabel();
    }

    async function loadAtlasProfiles(preferredId) {
      try {
        const res = await fetch('/v1/vision/atlas/profiles');
        const data = await res.json();
        atlasProfiles = data.profiles || [];
        const sel = document.getElementById('atlasGameSelect');
        const wantId = preferredId || (currentAtlasProfile && currentAtlasProfile.id) || (atlasProfiles[0] && atlasProfiles[0].id) || 'nte';
        sel.innerHTML = atlasProfiles.map(p =>
          `<option value="${esc(p.id)}">${esc(p.display_name)} (${p.entity_count || 0} 物件 / ${p.image_count || 0} 圖)</option>`
        ).join('');
        currentAtlasProfile = atlasProfiles.find(p => p.id === wantId) || atlasProfiles[0] || null;
        if (currentAtlasProfile) {
          sel.value = currentAtlasProfile.id;
          syncAtlasProfileInputs();
          await loadAtlasEntries(currentAtlasProfile.id);
          await loadAtlasCandidates(currentAtlasProfile.id);
        }
      } catch (err) {
        document.getElementById('atlasProfileMsg').textContent = '⚠️ 載入遊戲圖鑑失敗：' + err;
      }
    }

    async function loadAtlasCandidates(gameId) {
      if (!gameId) return;
      try {
        const res = await fetch('/v1/vision/atlas/candidates?game_id=' + encodeURIComponent(gameId));
        const data = await res.json();
        const cands = data.pending_candidates || [];
        document.getElementById('atlasCandCount').textContent = `(${cands.length})`;
        const rawCap = currentAtlasProfile && typeof currentAtlasProfile.daily_cloud_cap === 'number'
          ? currentAtlasProfile.daily_cloud_cap
          : 150;
        const capLabel = rawCap === 0 ? '不限' : String(rawCap);
        const backendTag = data.backend === 'dinov2_small+cv_elliptical' ? '🧠 DINOv2-small + OpenCV' : '📐 OpenCV';
        document.getElementById('atlasAutoMeta').textContent =
          `${backendTag} ｜ 今日雲端：${data.daily_cloud_used || 0}/${capLabel} ｜ 排隊中：${data.pending_jobs || 0} ｜ 處理中：${data.inflight_jobs || 0}`;

        const pList = document.getElementById('atlasPendingList');
        const candsSig = gameId + '|' + JSON.stringify(cands.map(c => [c.id, c.name, c.confidence, c.lore, c.image]));
        if (candsSig !== lastAtlasCandsRenderSig && !isUserInteractingInside(pList)) {
          lastAtlasCandsRenderSig = candsSig;
          if (!cands.length) {
            pList.innerHTML = '<div class="meta">暫無低信心待確認項目（≥85% 信心度將自動入庫；遊玩時遇到新角色會於背景自動學習）。</div>';
          } else {
            pList.innerHTML = cands.map(c => {
              const pct = Math.round((c.confidence || 0) * 100);
              const imgHtml = c.image
                ? `<img src="/v1/vision/atlas/pending-image/${encodeURIComponent(gameId)}/${encodeURIComponent(c.image)}?v=${encodeURIComponent(c.created_at || c.id)}" alt="${esc(c.name || '待確認候選角色截圖')}" style="width:52px;height:52px;object-fit:cover;border-radius:6px;border:1px solid #48547a;" />`
                : '';
              return `<div class="card" style="padding:8px;border-color:#6b5c2c;background:rgba(245,196,81,0.06);">
                <div class="row" style="align-items:flex-start;gap:10px;">
                  ${imgHtml}
                  <div style="flex:1;min-width:0;">
                    <div class="row" style="justify-content:space-between;">
                      <strong>[${esc(c.slot)}] ${esc(c.name)} <span class="badge b-trigger" style="margin-left:4px;">${pct}%</span></strong>
                      <div class="row">
                        <button type="button" class="primary" style="font-size:11px;padding:3px 8px;" data-action="approve-atlas-cand" data-game-id="${esc(gameId)}" data-id="${esc(c.id)}">✅ 確認入庫</button>
                        <button type="button" class="danger" style="font-size:11px;padding:3px 7px;" data-action="dismiss-atlas-cand" data-game-id="${esc(gameId)}" data-id="${esc(c.id)}" aria-label="捨棄候選項目 ${esc(c.name || '')}">✕</button>
                      </div>
                    </div>
                    <div class="field-row" style="margin-top:5px;grid-template-columns:0.8fr 1.4fr;">
                      <input type="text" id="candName_${esc(c.id)}" aria-label="${esc((c.name || '候選') + ' 名稱')}" value="${esc(c.name)}" placeholder="名稱" style="font-size:11.5px;padding:4px 6px;" />
                      <input type="text" id="candLore_${esc(c.id)}" aria-label="${esc((c.name || '候選') + ' 知識卡')}" value="${esc(c.lore || '')}" placeholder="知識卡" style="font-size:11.5px;padding:4px 6px;" />
                    </div>
                    ${c.reason ? `<div class="meta" style="margin-top:3px;">依據：${esc(c.reason)}</div>` : ''}
                  </div>
                </div>
              </div>`;
            }).join('');
          }
        }

        const evBox = document.getElementById('atlasAutoEvents');
        const evs = data.recent_events || [];
        evBox.innerHTML = evs.length
          ? evs.slice(0, 8).map(e => `<div class="meta" style="font-size:11.5px;color:#b8c7ea;">[${esc(e.ts)}] ${esc(e.detail || e.status)}</div>`).join('')
          : '';
      } catch (_err) {}
    }

    window.approveAtlasCand = async function(gameId, candId) {
      const nameEl = document.getElementById('candName_' + candId);
      const loreEl = document.getElementById('candLore_' + candId);
      await fetch('/v1/vision/atlas/candidates/approve', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          game_id: gameId,
          candidate_id: candId,
          overrides: {
            name: nameEl ? nameEl.value.trim() : undefined,
            lore: loreEl ? loreEl.value.trim() : undefined,
          },
        }),
      });
      atlasCacheVer += 1;
      await loadAtlasProfiles(gameId);
    };

    window.dismissAtlasCand = async function(gameId, candId) {
      await fetch('/v1/vision/atlas/candidates/dismiss', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ game_id: gameId, candidate_id: candId }),
      });
      await loadAtlasCandidates(gameId);
    };

    async function loadAtlasEntries(gameId) {
      if (!gameId) return;
      try {
        const res = await fetch('/v1/vision/atlas/entries?game_id=' + encodeURIComponent(gameId));
        const data = await res.json();
        const list = data.entries || [];
        atlasEntriesById = new Map(list.map(ent => [String(ent.id), ent]));
        document.getElementById('atlasEntCount').textContent = `(${list.length})`;
        const box = document.getElementById('atlasEntriesList');
        if (!list.length) {
          box.innerHTML = '<div class="empty">此遊戲尚未登錄角色或物件圖鑑。請擷取遊戲畫面並從左側裁切角色頭像存入！</div>';
          return;
        }
        box.innerHTML = list.map(ent => {
          const isBossThumb = ent.category === 'boss';
          const thumbStyle = isBossThumb
            ? 'width:136px;height:44px;object-fit:contain;background:#0a0d16;border-radius:6px;border:1px solid #4d3640;'
            : 'width:54px;height:54px;object-fit:cover;border-radius:6px;border:1px solid #354166;';
          const imgVer = encodeURIComponent((ent.created_at || '') + '_' + atlasCacheVer);
          const thumbs = (ent.images || []).map(img => `
            <div style="position:relative;display:inline-block;">
              <img src="/v1/vision/atlas/image/${encodeURIComponent(gameId)}/${encodeURIComponent(img)}?v=${imgVer}" alt="${esc((ent.name || '圖鑑項目') + ' 參考圖')}" style="${thumbStyle}" />
              <button type="button" title="刪除此參考圖" aria-label="刪除 ${esc(ent.name || '圖鑑項目')} 的參考圖" data-action="delete-atlas-entity" data-game-id="${esc(gameId)}" data-id="${esc(ent.id)}" data-image="${esc(img)}" style="position:absolute;top:-5px;right:-5px;padding:0 4px;font-size:10px;line-height:14px;border-radius:999px;background:#3a1922;border-color:#ff7675;color:#ffd0d0;">×</button>
            </div>
          `).join('');
          return `<div class="card" style="padding:10px;">
            <div class="row" style="justify-content:space-between;">
              <div>
                <strong style="font-size:14px;color:#fff;">${esc(ent.name)}</strong>
                <span class="badge b-wow" style="margin-left:6px;">${esc(ent.category)}</span>
                ${(ent.aliases || []).length ? `<span class="meta" style="margin-left:6px;">別名：${esc(ent.aliases.join(' / '))}</span>` : ''}
              </div>
              <div class="row">
                <button type="button" style="font-size:11px;padding:3px 7px;" data-action="prefill-atlas-entity" data-id="${esc(ent.id)}">✏️ 編輯 / 加圖</button>
                <button type="button" class="danger" style="font-size:11px;padding:3px 7px;" data-action="delete-atlas-entity" data-game-id="${esc(gameId)}" data-id="${esc(ent.id)}" data-image="" aria-label="刪除 ${esc(ent.name || '圖鑑項目')}">🗑️</button>
              </div>
            </div>
            ${ent.lore ? `<div class="meta" style="margin-top:4px;color:#cfd9f5;">📖 ${esc(ent.lore)}</div>` : ''}
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">${thumbs || '<span class="meta">（純文字/OCR 詞條，無參考圖）</span>'}</div>
          </div>`;
        }).join('');
      } catch (err) {
        document.getElementById('atlasEntriesList').innerHTML = `<div class="empty">載入失敗：${esc(err)}</div>`;
      }
    }

    window.prefillAtlasEntity = function(ent) {
      if (!ent) return;
      document.getElementById('atlasEntName').value = ent.name || '';
      document.getElementById('atlasEntCategory').value = ent.category || 'character';
      document.getElementById('atlasEntAliases').value = (ent.aliases || []).join(', ');
      document.getElementById('atlasEntTags').value = (ent.tags || []).join(', ');
      document.getElementById('atlasEntLore').value = ent.lore || '';
      document.getElementById('atlasSaveEntMsg').textContent = `✏️ 已載入「${ent.name}」，可直接新增多一張角度參考圖或修改知識卡！`;
    };

    window.deleteAtlasEntity = async function(gameId, entityId, imgName) {
      await fetch('/v1/vision/atlas/entries/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ game_id: gameId, entity_id: entityId, image_name: imgName || '' }),
      });
      atlasCacheVer += 1;
      await loadAtlasProfiles(gameId);
    };

    function renderAtlasTestResult(res) {
      const box = document.getElementById('atlasTestResult');
      const timing = document.getElementById('atlasTestTiming');
      if (!res || !res.ok) {
        box.innerHTML = `<span style="color:#ff9494;">⚠️ ${esc((res && res.error) || '測試失敗')}</span>`;
        return;
      }
      timing.textContent = `${res.elapsed_ms ?? 0} ms` + (res.ocr_ms ? ` (含 OCR ${res.ocr_ms}ms)` : '');
      const rows = (res.roi_matches || []).map(m => {
        const pct = Math.round((m.score || 0) * 100);
        const hitTxt = m.matched
          ? `<span style="color:#7ef5b5;font-weight:700;">✅ ${esc(m.name)} (${pct}% · ${esc(m.source)})</span>`
          : (m.best_candidate ? `<span style="color:#ffd479;">未達門檻（最接近：${esc(m.best_candidate)} ${pct}%）</span>` : '<span class="meta">未命中</span>');
        const ocrPart = m.ocr_text ? `<div class="meta" style="color:#9de8ff;">OCR：${esc(m.ocr_text)}</div>` : '';
        return `<div style="padding:6px 8px;border-radius:6px;background:#0e1220;border:1px solid #262f4b;margin-bottom:6px;">
          <div class="row" style="justify-content:space-between;"><strong>[${esc(m.slot)}]</strong> ${hitTxt}</div>
          ${ocrPart}
        </div>`;
      }).join('');
      const promptHtml = res.prompt_block
        ? `<div class="ev" style="margin-top:8px;white-space:pre-wrap;font-size:11.5px;">${esc(res.prompt_block)}</div>`
        : '<div class="meta" style="margin-top:6px;">（目前未有命中項目可注入 VLM Prompt；請先標定 ROI 並存入角色參考圖）</div>';
      box.innerHTML = (rows || '<div class="meta">尚未標定任何 ROI。</div>') + promptHtml;
    }

    async function captureAtlasCalFrame(delaySec) {
      const info = document.getElementById('atlasCaptureInfo');
      if (delaySec > 0) {
        for (let i = delaySec; i > 0; i--) {
          info.textContent = `⏱️ ${i} 秒後擷取遊戲畫面，請立即 Alt+Tab 切換至遊戲...`;
          await new Promise(r => setTimeout(r, 1000));
        }
      }
      info.textContent = '📸 擷取遊戲畫面中...';
      try {
        const res = await fetch('/v1/vision/atlas/capture-cal', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ game_id: currentAtlasProfile ? currentAtlasProfile.id : '' }),
        });
        const data = await res.json();
        if (!data.ok) {
          info.textContent = '⚠️ 擷取失敗：' + (data.reason || data.error || 'unknown');
          return;
        }
        atlasFrameId = data.frame_id;
        info.textContent = `✅ 已擷取：${data.app_title || data.process_name} (${data.width}x${data.height}) ｜ 可直接拖曳框選 ROI 或裁切頭像！`;
        const img = new Image();
        img.onload = () => {
          atlasImgObj = img;
          const canvas = document.getElementById('atlasCanvas');
          canvas.width = 960;
          canvas.height = Math.round(960 * img.naturalHeight / Math.max(1, img.naturalWidth));
          drawAtlasCanvas();
          updateAtlasCropBoxLabel();
        };
        img.src = '/v1/vision/frame/' + encodeURIComponent(atlasFrameId) + '?raw=1&v=' + encodeURIComponent(atlasFrameId);
        if (data.atlas_result) {
          renderAtlasTestResult(data.atlas_result);
        }
      } catch (err) {
        info.textContent = '⚠️ 擷取請求錯誤：' + err;
      }
    }

    document.getElementById('atlasGameSelect').onchange = async e => {
      const gid = e.target.value;
      currentAtlasProfile = atlasProfiles.find(p => p.id === gid) || null;
      syncAtlasProfileInputs();
      await loadAtlasEntries(gid);
      await loadAtlasCandidates(gid);
    };

    const newGameModal = document.getElementById('newGameModal');
    const teacherHintModal = document.getElementById('teacherHintModal');

    document.getElementById('atlasNewGameBtn').onclick = () => {
      document.getElementById('ngNameInput').value = '';
      document.getElementById('ngIdInput').value = 'game_' + Date.now().toString().slice(-4);
      document.getElementById('ngProcInput').value = '';
      document.getElementById('ngErrorMsg').textContent = '';
      openModal(newGameModal, document.getElementById('ngNameInput'));
    };

    document.getElementById('closeNewGameBtn').onclick = () => closeModal(newGameModal);
    document.getElementById('cancelNewGameBtn').onclick = () => closeModal(newGameModal);
    document.getElementById('newGameForm').addEventListener('submit', async e => {
      e.preventDefault();
      const rawName = document.getElementById('ngNameInput').value.trim();
      const rawId = document.getElementById('ngIdInput').value.trim();
      const rawProc = document.getElementById('ngProcInput').value.trim();
      const errEl = document.getElementById('ngErrorMsg');
      if (!rawName) {
        errEl.textContent = '請輸入遊戲名稱。';
        document.getElementById('ngNameInput').focus();
        return;
      }
      if (!rawId || !/^[a-zA-Z0-9_-]+$/.test(rawId)) {
        errEl.textContent = '英文代碼僅能包含英文字母、數字、底線或連字號。';
        document.getElementById('ngIdInput').focus();
        return;
      }
      errEl.textContent = '';
      try {
        const res = await fetch('/v1/vision/atlas/profile', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            id: rawId,
            display_name: rawName,
            match_process: rawProc ? rawProc.split(',').map(s => s.trim()).filter(Boolean) : [],
            match_title: [rawName],
            match_threshold: 0.68,
            enabled: true,
            rois: {},
          }),
        });
        const data = await res.json();
        if (data.ok && data.profile) {
          closeModal(newGameModal);
          const msg = `✅ 已新增遊戲設定檔：${data.profile.display_name}`;
          document.getElementById('atlasProfileMsg').textContent = msg;
          showToast(msg, 'ok');
          await loadAtlasProfiles(data.profile.id);
        } else {
          errEl.textContent = '新增失敗：' + ((data && data.error) || 'unknown');
        }
      } catch (err) {
        errEl.textContent = '請求錯誤：' + err;
      }
    });

    document.getElementById('closeTeacherHintBtn').onclick = cancelTeacherHintModal;
    document.getElementById('cancelTeacherHintBtn').onclick = cancelTeacherHintModal;
    document.getElementById('teacherHintForm').addEventListener('submit', e => {
      e.preventDefault();
      const val = document.getElementById('teacherHintInput').value;
      const resolver = teacherHintResolve;
      teacherHintResolve = null;
      closeModal(teacherHintModal);
      if (resolver) resolver(val);
    });

    // Global modal backdrop click & Escape close
    [correctModal, newGameModal, teacherHintModal].forEach(modalEl => {
      if (!modalEl) return;
      modalEl.addEventListener('click', e => {
        if (e.target !== modalEl) return;
        if (modalEl === teacherHintModal) cancelTeacherHintModal();
        else closeModal(modalEl);
      });
    });
    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape') return;
      if (!openModalStack.length) return;
      const top = openModalStack[openModalStack.length - 1].modalEl;
      if (top === teacherHintModal) cancelTeacherHintModal();
      else closeModal(top);
    });

    // Delegated click handler for all static & dynamic data-action buttons
    document.addEventListener('click', e => {
      const btn = e.target.closest('[data-action]');
      if (!btn) return;
      const action = btn.dataset.action;
      switch (action) {
        case 'switch-tab':
          switchDebugTab(btn.dataset.tabTarget || 'logs', btn.dataset.scrollId || '');
          break;
        case 'toggle-stream-runtime':
          toggleStreamRuntimeQuick();
          break;
        case 'run-quick-test':
          runQuickTestOnce();
          break;
        case 'apply-stream-preset':
          applyStreamPreset(btn.dataset.preset || '');
          break;
        case 'hide-element': {
          const target = document.getElementById(btn.dataset.targetId || '');
          if (target) target.style.display = 'none';
          break;
        }
        case 'send-frame-teacher': {
          const idx = Number(btn.dataset.idx);
          if (Number.isInteger(idx) && idx >= 0) sendFrameToTeacher(idx);
          break;
        }
        case 'open-correct-modal': {
          const idx = Number(btn.dataset.idx);
          if (Number.isInteger(idx) && idx >= 0) openCorrectModal(idx);
          break;
        }
        case 'remove-char': {
          const idx = Number(btn.dataset.idx);
          if (Number.isInteger(idx) && idx >= 0) removeChar(idx);
          break;
        }
        case 'clear-single-roi':
          if (btn.dataset.slot) clearSingleRoi(btn.dataset.slot);
          break;
        case 'relabel-teacher':
          relabelWithTeacher(btn.dataset.id || '', btn.dataset.isDraft === 'true');
          break;
        case 'approve-draft-sample':
          approveDraftSample(btn.dataset.id || '');
          break;
        case 'dismiss-draft-sample':
          dismissDraftSample(btn.dataset.id || '');
          break;
        case 'compare-thinking-sample':
          compareThinkingSample(btn.dataset.id || '');
          break;
        case 'toggle-pin-sample':
          togglePinSample(btn.dataset.id || '', btn.dataset.pinned === 'true');
          break;
        case 'delete-sample':
          deleteSample(btn.dataset.id || '');
          break;
        case 'approve-atlas-cand':
          approveAtlasCand(btn.dataset.gameId || '', btn.dataset.id || '');
          break;
        case 'dismiss-atlas-cand':
          dismissAtlasCand(btn.dataset.gameId || '', btn.dataset.id || '');
          break;
        case 'prefill-atlas-entity': {
          const ent = atlasEntriesById.get(btn.dataset.id || '');
          if (ent) prefillAtlasEntity(ent);
          break;
        }
        case 'delete-atlas-entity':
          deleteAtlasEntity(btn.dataset.gameId || '', btn.dataset.id || '', btn.dataset.image || '');
          break;
        default:
          break;
      }
    });

    document.getElementById('atlasSaveProfileBtn').onclick = async () => {
      if (!currentAtlasProfile) return;
      const parsedCap = parseInt(document.getElementById('atlasDailyCap').value, 10);
      const payload = {
        ...currentAtlasProfile,
        display_name: document.getElementById('atlasDispName').value.trim() || currentAtlasProfile.id,
        match_process: document.getElementById('atlasProcs').value.split(',').map(s => s.trim()).filter(Boolean),
        match_title: document.getElementById('atlasTitles').value.split(',').map(s => s.trim()).filter(Boolean),
        match_threshold: parseFloat(document.getElementById('atlasThreshold').value) || 0.68,
        auto_enroll_threshold: parseFloat(document.getElementById('atlasAutoEnrollTh').value) || 0.85,
        daily_cloud_cap: Number.isFinite(parsedCap) && parsedCap >= 0 ? parsedCap : 150,
        enabled: document.getElementById('atlasEnabledChk').checked,
        auto_learn: document.getElementById('atlasAutoLearnChk').checked,
      };
      const res = await fetch('/v1/vision/atlas/profile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (data.ok) {
        document.getElementById('atlasProfileMsg').textContent = '✅ 已儲存遊戲設定檔與 ROI（自動熱重載生效）！';
        await loadAtlasProfiles(data.profile.id);
      }
    };

    document.getElementById('atlasClearSlotBtn').onclick = () => {
      if (atlasActiveSlot === 'CROP_ONLY') {
        atlasCustomCropBox = null;
      } else if (currentAtlasProfile && currentAtlasProfile.rois) {
        delete currentAtlasProfile.rois[atlasActiveSlot];
      }
      renderAtlasSlotButtons();
      drawAtlasCanvas();
      updateAtlasCropBoxLabel();
    };

    document.getElementById('atlasCaptureDelayBtn').onclick = () => captureAtlasCalFrame(3);
    document.getElementById('atlasCaptureNowBtn').onclick = () => captureAtlasCalFrame(0);
    document.getElementById('atlasAutoCalBtn').onclick = async () => {
      if (!currentAtlasProfile || !atlasFrameId) {
        document.getElementById('atlasProfileMsg').textContent = '⚠️ 請先點「⏱️ 3 秒後擷取」或「📸 立即擷取」取得一張遊戲畫面';
        return;
      }
      const msg = document.getElementById('atlasProfileMsg');
      msg.textContent = '🤖 已派發雲端 Gemini Vision 自動框選 HUD 任務，請稍候數秒（需保持桌寵開啟）...';
      const res = await fetch('/v1/vision/atlas/trigger-auto-cal', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ game_id: currentAtlasProfile.id, frame_id: atlasFrameId }),
      });
      const data = await res.json();
      if (!data.ok) {
        msg.textContent = '⚠️ 觸發失敗：' + (data.error || 'unknown');
        return;
      }
      await loadAtlasCandidates(currentAtlasProfile.id);
      setTimeout(() => loadAtlasProfiles(currentAtlasProfile.id), 6500);
    };
    document.getElementById('atlasReloadBtn').onclick = () => {
      atlasCacheVer += 1;
      loadAtlasProfiles(currentAtlasProfile ? currentAtlasProfile.id : '');
    };

    document.getElementById('atlasAddEntBtn').onclick = async () => {
      if (!currentAtlasProfile) return;
      const name = document.getElementById('atlasEntName').value.trim();
      const msg = document.getElementById('atlasSaveEntMsg');
      if (!name) {
        msg.textContent = '⚠️ 請填寫角色／物件名稱';
        return;
      }
      const box = getAtlasCropTargetBox();
      const payload = {
        game_id: currentAtlasProfile.id,
        name,
        category: document.getElementById('atlasEntCategory').value,
        aliases: document.getElementById('atlasEntAliases').value,
        tags: document.getElementById('atlasEntTags').value,
        lore: document.getElementById('atlasEntLore').value.trim(),
        frame_id: atlasFrameId || '',
        box: box || null,
        roi_slot: atlasActiveSlot !== 'CROP_ONLY' ? atlasActiveSlot : '',
      };
      msg.textContent = '⏳ 寫入圖鑑中...';
      const res = await fetch('/v1/vision/atlas/entries', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (data.ok) {
        atlasCacheVer += 1;
        msg.textContent = `✅ 已存入「${data.entity.name}」（目前共 ${(data.entity.images || []).length} 張參考圖）！`;
        await loadAtlasProfiles(currentAtlasProfile.id);
      } else {
        msg.textContent = '⚠️ 失敗：' + (data.error || 'unknown');
      }
    };

    document.getElementById('atlasTestMatchBtn').onclick = async () => {
      if (!currentAtlasProfile || !atlasFrameId) {
        renderAtlasTestResult({ ok: false, error: '請先擷取遊戲畫面' });
        return;
      }
      // Save latest ROI edits first so test-match uses what is drawn on canvas
      await document.getElementById('atlasSaveProfileBtn').onclick();
      const res = await fetch('/v1/vision/atlas/test-match', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ game_id: currentAtlasProfile.id, frame_id: atlasFrameId }),
      });
      const data = await res.json();
      renderAtlasTestResult(data);
    };

    renderSlotButtons();
    renderAtlasSlotButtons();
    loadLogs();

    function shouldPollLogsTab(tab) {
      return tab === 'logs' || tab === 'stream' || tab === 'game-atlas' || tab === 'wow-samples';
    }

    document.addEventListener('visibilitychange', () => {
      if (document.hidden) return;
      const tab = getActiveTab();
      if (autoChk.checked && shouldPollLogsTab(tab)) loadLogs();
      if (tab === 'wow-cal') {
        const bChk = document.getElementById('bridgeAutoChk');
        if (bChk && bChk.checked) fetchBridgeTelemetry(false);
      }
    });

    setInterval(() => {
      if (document.hidden || !autoChk.checked) return;
      if (shouldPollLogsTab(getActiveTab())) loadLogs();
    }, 2000);
    setInterval(() => {
      if (document.hidden || getActiveTab() !== 'wow-cal') return;
      const bChk = document.getElementById('bridgeAutoChk');
      if (bChk && bChk.checked) fetchBridgeTelemetry(false);
    }, 2000);
