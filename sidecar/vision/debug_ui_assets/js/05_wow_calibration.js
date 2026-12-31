/**
 * WoW ROI calibrator canvas, character/ROI lists, profile load/save, and frame capture.
 * Load order: 5/11 (depends on 01_core_state.js).
 */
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

