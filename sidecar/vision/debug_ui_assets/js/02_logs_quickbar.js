/**
 * Stream preset metadata, header/quickbar rendering, and tab/search/status filter listeners.
 * Load order: 2/11 (depends on 01_core_state.js).
 */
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

