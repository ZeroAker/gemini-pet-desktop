/**
 * New-game/teacher-hint modals, centralized data-action event delegation, and startup/polling timers.
 * Load order: 11/11 (must load last; wires delegation and starts document.hidden-aware pollers).
 */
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
