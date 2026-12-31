/**
 * Game Visual Atlas profile/entity/candidate loaders, test-match rendering, and calibration capture.
 * Load order: 10/11 (depends on 01_core_state.js, 09_atlas_canvas.js).
 */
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

