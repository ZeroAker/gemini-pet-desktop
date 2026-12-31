/**
 * Unified Stage B sample/draft list loaders and thinking-level comparison UI.
 * Load order: 7/11 (depends on 01_core_state.js, 06_samples_modal.js).
 */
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

