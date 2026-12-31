/**
 * Correction modal controls and manual sample saving handlers.
 * Load order: 6/11 (depends on 01_core_state.js, 03_logs_render.js).
 */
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

