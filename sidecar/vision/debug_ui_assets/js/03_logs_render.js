/**
 * Render signatures, interaction guard, filtered log card rendering, and log polling.
 * Load order: 3/11 (depends on 01_core_state.js, 02_logs_quickbar.js).
 */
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

