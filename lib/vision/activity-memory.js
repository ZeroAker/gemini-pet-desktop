/**
 * Short-term in-memory screen activity history and task-continuity tracker (30-min TTL).
 * Public API: { createActivityMemory }.
 * Invariant: Pure in-memory state; zero Electron, filesystem, or network I/O.
 */
const MAX_RECENT_OBSERVATIONS = 10;
const OBSERVATION_TTL_MS = 30 * 60 * 1000;
const GENERIC_KEYWORD_STOPWORDS = new Set([
  'windows',
  'desktop',
  'screen',
  'app',
  'window',
  'browser',
  'chrome',
  'edge',
  'firefox',
  'pc',
  'computer',
  '畫面',
  '電腦',
  '視窗',
  '瀏覽器',
  '網頁',
]);

// Broad app/platform/genre tags must NOT trigger fake task continuity between unrelated moments A and B
const CONTINUITY_UMBRELLA_KEYWORDS = new Set([
  'wow',
  'wow-forever',
  'wow-retail',
  '魔獸世界',
  'nte',
  '異環',
  'action-rpg',
  'youtube',
  'youtube shorts',
  'video',
  'shorts',
  'bilibili',
  'twitch',
  'stream',
  'streaming',
  'gaming',
  'dungeon',
  'raid',
  'comments',
  'combat',
  'menu',
  'ui',
]);

function normalizeAppKey(appTitle) {
  const raw = String(appTitle || '').trim().toLowerCase();
  if (!raw) return '';
  // Group by primary app / process segment to avoid resetting timer on minor tab title tweaks
  const parts = raw.split(/\s+[-–—|]\s+/);
  return (parts[parts.length - 1] || raw).slice(0, 80);
}

function normalizeKeywords(rawKeywords, appTitle) {
  const out = [];
  const seen = new Set();
  if (Array.isArray(rawKeywords)) {
    for (const item of rawKeywords) {
      if (typeof item !== 'string') continue;
      const clean = item.trim().toLowerCase().slice(0, 32);
      if (!clean || clean.length < 2 || GENERIC_KEYWORD_STOPWORDS.has(clean) || seen.has(clean)) continue;
      seen.add(clean);
      out.push(clean);
      if (out.length >= 5) break;
    }
  }
  if (out.length === 0) {
    const fallbackApp = normalizeAppKey(appTitle);
    if (fallbackApp && !GENERIC_KEYWORD_STOPWORDS.has(fallbackApp)) {
      out.push(fallbackApp.slice(0, 32));
    }
  }
  return out;
}

function intersectKeywords(listA, listB) {
  if (!Array.isArray(listA) || !Array.isArray(listB) || listA.length === 0 || listB.length === 0) return [];
  const setB = new Set(listB);
  return listA.filter((kw) => setB.has(kw));
}

function intersectSpecificKeywords(listA, listB) {
  return intersectKeywords(listA, listB).filter((kw) => !CONTINUITY_UMBRELLA_KEYWORDS.has(kw));
}

function createActivityMemory() {
  let currentSessionAppKey = '';
  let currentSessionStartedAt = 0;
  const recentObservations = [];

  function pruneOldObservations(now) {
    while (recentObservations.length > 0 && now - recentObservations[0].ts > OBSERVATION_TTL_MS) {
      recentObservations.shift();
    }
  }

  function evaluateTaskContinuity(keywords, appTitle, fallbackStaySec) {
    const now = Date.now();
    pruneOldObservations(now);

    const appKey = normalizeAppKey(appTitle);
    const last = recentObservations.length > 0 ? recentObservations[recentObservations.length - 1] : null;

    // 1. Immediate continuity (require SPECIFIC shared keyword — same app alone only keeps stay_sec timer!)
    let sameAppWithLast = false;
    if (last) {
      const matchedWithLast = intersectSpecificKeywords(keywords, last.keywords);
      sameAppWithLast = Boolean(appKey && appKey === currentSessionAppKey);
      if (sameAppWithLast) {
        if (currentSessionStartedAt <= 0) {
          currentSessionStartedAt = last.ts || now;
        }
        if (appKey) currentSessionAppKey = appKey;
      }
      if (matchedWithLast.length > 0) {
        if (currentSessionStartedAt <= 0) {
          currentSessionStartedAt = last.ts || now;
        }
        if (appKey) currentSessionAppKey = appKey;
        return {
          continuity: 'same_task',
          matched_keywords: matchedWithLast,
          stay_sec: Math.max(0, Math.round((now - currentSessionStartedAt) / 1000)),
          returned_after_sec: undefined,
        };
      }
    }

    // 2. Return-to-task continuity (only when a SPECIFIC non-umbrella keyword matches earlier A)
    if (recentObservations.length >= 2 && keywords.length > 0) {
      for (let i = recentObservations.length - 2; i >= 0; i -= 1) {
        const earlier = recentObservations[i];
        const matchedEarlier = intersectSpecificKeywords(keywords, earlier.keywords);
        if (matchedEarlier.length > 0) {
          if (!sameAppWithLast) {
            currentSessionAppKey = appKey;
            currentSessionStartedAt = now;
          }
          return {
            continuity: 'returned_to_task',
            matched_keywords: matchedEarlier,
            stay_sec: sameAppWithLast ? Math.max(0, Math.round((now - currentSessionStartedAt) / 1000)) : 0,
            returned_after_sec: Math.max(1, Math.round((now - earlier.ts) / 1000)),
          };
        }
      }
    }

    // 3. Brand new task (preserve app stay_sec when still in same app, without forcing fake continuity)
    if (sameAppWithLast) {
      return {
        continuity: 'new_task',
        matched_keywords: [],
        stay_sec: Math.max(0, Math.round((now - currentSessionStartedAt) / 1000)),
        returned_after_sec: undefined,
      };
    }
    currentSessionAppKey = appKey;
    currentSessionStartedAt = now;
    const initialStay =
      typeof fallbackStaySec === 'number' && Number.isFinite(fallbackStaySec) && fallbackStaySec >= 0
        ? Math.round(fallbackStaySec)
        : 0;
    return {
      continuity: 'new_task',
      matched_keywords: [],
      stay_sec: initialStay,
      returned_after_sec: undefined,
    };
  }

  function getRecentMemorySnapshot() {
    const now = Date.now();
    pruneOldObservations(now);
    return recentObservations.slice(-6).map((item) => ({
      age_sec: Math.max(0, Math.round((now - item.ts) / 1000)),
      app_title: item.app_title,
      summary: item.summary,
      keywords: item.keywords,
    }));
  }

  function recordObservation(appTitle, summary, keywords) {
    const cleanSummary = String(summary || '').trim().slice(0, 200);
    if (!cleanSummary) return;
    recentObservations.push({
      ts: Date.now(),
      app_title: String(appTitle || '').trim().slice(0, 100),
      summary: cleanSummary,
      keywords: Array.isArray(keywords) ? keywords : [],
    });
    while (recentObservations.length > MAX_RECENT_OBSERVATIONS) {
      recentObservations.shift();
    }
  }

  return {
    normalizeKeywords,
    evaluateTaskContinuity,
    getRecentMemorySnapshot,
    recordObservation,
  };
}

module.exports = {
  normalizeAppKey,
  normalizeKeywords,
  intersectKeywords,
  createActivityMemory,
};
