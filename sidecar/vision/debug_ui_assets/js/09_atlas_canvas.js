/**
 * Game Visual Atlas (Stage A) ROI slot metadata, state, crop box math, and canvas interactions.
 * Load order: 9/11 (depends on 01_core_state.js).
 */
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

