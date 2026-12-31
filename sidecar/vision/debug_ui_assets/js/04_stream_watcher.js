/**
 * Stream Watcher status polling, mode buttons, preset/runtime handlers, and config save.
 * Load order: 4/11 (depends on 01_core_state.js, 02_logs_quickbar.js).
 */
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

