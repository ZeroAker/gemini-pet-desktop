/**
 * GeminiPetBridge live telemetry detector panel rendering and polling actions.
 * Load order: 8/11 (depends on 01_core_state.js).
 */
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

