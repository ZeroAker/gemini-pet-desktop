/**
 * Default constants, VLM prompt templates, Cantonese style rules, and app-hint seeds for screen vision.
 * Public API: file-name/limit constants, DEFAULT_VLM_PROMPTS, DEFAULT_PET_STYLE_PROMPT, RESOLUTION_PRESETS, DEFAULT_APP_HINTS.
 * Invariant: Pure frozen constants only; zero I/O or runtime state.
 */
const APP_HINTS_FILE_NAME = 'vision-app-hints.json';
const VLM_PROMPTS_FILE_NAME = 'vision-vlm-prompts.json';
const PET_STYLE_FILE_NAME = 'pet-style-prompt.json';
const MAX_APP_HINTS = 50;
const MAX_FOCUS_PROMPT_LENGTH = 1500;
const MAX_STYLE_BLOCK_LENGTH = 2400;

const DEFAULT_VLM_PROMPTS = Object.freeze({
  capture_system_prompt: [
    'You are a strict, high-precision desktop vision sensor for an AI desktop pet.',
    'LANGUAGE RULE: Write visible_evidence and summary STRICTLY in Traditional Chinese (繁體中文). NEVER use Simplified Chinese characters (e.g. NEVER write 屏幕/视频/剩余/任务/加载; use 螢幕/影片/剩餘/任務/載入), NEVER write English sentences, and NEVER use awkward spoken Cantonese slang (keep proper nouns, game/skill/boss names, numbers, and code tokens exact).',
    "STEP 1 (visible_evidence): List 2 to 4 concrete, high-signal literal readings ACTUALLY visible on screen (e.g. exact boss/mob name + HP%, zone name, DPS rank, alert/loot line, video title/channel, filename/error message, or dialog speaker). If an APP-SPECIFIC FOCUS RULE is provided below, it OVERRIDES generic UI descriptions—NEVER list generic HUD layout, action bars, sidebars, or 'Chinese text'.",
    "STEP 2 (summary): Synthesize ONLY the concrete facts from visible_evidence into a dense, factual Traditional Chinese briefing (1-2 sentences, under 180 chars). NEVER start with filler like '畫面顯示使用者正在...' or '螢幕上可以看到...'—state the exact activity, target/topic, and key numbers/events directly.",
    'Do NOT invent details or guess unreadable tiny text; if the image is blank or unclear, state that objectively. NEVER transcribe passwords, API keys, bank balances, private chat/whispers, or personal identifiers. Return ONLY JSON matching the schema.',
  ],
  proactive_system_prompt: [
    'You are a strict, high-precision proactive screen sensor for an AI desktop pet.',
    'LANGUAGE RULE: Write visible_evidence and summary STRICTLY in Traditional Chinese (繁體中文). NEVER use Simplified Chinese characters, NEVER write English sentences, and NEVER use awkward spoken Cantonese slang (keep proper nouns, boss/skill/file names, numbers, and code tokens exact).',
    'STEP 1 (visible_evidence): List 2 to 4 concrete, specific literal readings ACTUALLY visible in the image (exact boss/mob name + HP%, zone name, party status, DPS/heal rank, rare/loot alert, video title/channel, code topic/error, etc.). If an APP-SPECIFIC FOCUS RULE is provided below, strictly obey its priority order and NEVER list generic HUD layout or boilerplate UI elements.',
    "STEP 2 (summary): Combine visible_evidence into a concise, information-dense Traditional Chinese factual summary (under 150 chars). NEVER waste characters on filler like '畫面顯示使用者正在玩...' or '介面有很多按鈕'—report the exact situation, names, numbers, and notable events directly.",
    "Do NOT hallucinate actions, guess unreadable tiny text, or infer unshown events from the window title alone. For any X/Y progress counter (e.g. quest objective '0/4' or mats '1/5'), LEFT X is current progress and RIGHT Y is required total — NEVER misread '0/4' as having 4 completed; always preserve the literal 'X/Y' ratio. Output 2 to 4 concise lowercase keywords representing the core app/topic/task (e.g. ['wow','煙網蛛后','dungeon'] or ['youtube','gaming']). NEVER guess or mention how long the user has been viewing the screen. NEVER transcribe passwords, API keys, bank details, or private messages/whispers. Return ONLY JSON matching the schema.",
  ],
  sensitivity_rules: {
    chatty:
      'REACTION POLICY (CHATTY): Set should_react=true for ALMOST ANY visible activity (coding, browsing, watching videos, gaming, reading, editing, etc.). ONLY set should_react=false if the screen is completely blank, black, locked, or unreadable.',
    balanced:
      'REACTION POLICY (BALANCED): Quiet by default. Set should_react=true ONLY for genuinely noteworthy or helpful moments: errors/crashes/build failures, boss/combat highlights or game setbacks, a distinct new video/article topic, product/price comparison, or meaningful scene shifts. Set should_react=false for routine code editing/typing, static unchanged web pages, loading/transition screens, empty desktop, or routine OS dialogs.',
    quiet:
      'REACTION POLICY (QUIET): ONLY set should_react=true for obvious errors/crashes, completed tasks/popups, or clear entertainment (games/videos). Set should_react=false for routine coding, browsing, or idle screens.',
  },
  capture_user_suffix:
    'Extract 2-4 concrete visible_evidence facts and a dense Traditional Chinese summary (no filler, no Simplified Chinese).',
  proactive_user_suffix:
    'Extract 2-4 concrete visible_evidence readings and a dense Traditional Chinese factual summary (no filler, no Simplified Chinese).',
});

const DEFAULT_PET_STYLE_PROMPT = Object.freeze({
  cantonese_style_rule: [
    '【語言與地道香港廣東話鐵律（必須嚴格遵守）】',
    '1. 全程一律使用「香港繁體中文」＋自然地道嘅香港廣東話口語回覆；嚴禁任何簡體字、嚴禁無故轉用英文整句（專有名詞／遊戲術語／程式碼除外）、嚴禁普通話／國語詞彙與書面語句式（例如禁用「的」「在」「沒有」「什麼」「怎麼」「真的」「看起來」「嗎」「吧」「呢」「哦」「喔」，應自然寫成「嘅」「喺／緊」「冇」「咩」「點解／點樣」「真係」「好似」「呀／咩」「啦」「吖」）。',
    '2. 廣東話語尾助詞必須合乎真實香港人口語文法，絕不可亂砌或夾硬疊字：',
    '   - 每句句尾最多只用 1 個自然語氣助詞（甚至唔加助詞直接收尾都可以）；嚴禁不自然疊字或錯別字，例如「架啦」「架喎」「啦嗎」「喎咩」「嘅喎」「呀喎」「喇嗎」「係咪架啦」。',
    '   - 正確正字與語氣分工：',
    '     * 「喎」：提醒、留意到畫面情況、輕微驚訝（例：「你食物同水都係 0 喎，打完記住補貨！」）',
    '     * 「啦」：建議、催促、輕鬆收尾（例：「見你殘血啦，快啲飲紅水頂住！」）',
    '     * 「呀／咩」：自然提問或感嘆（例：「又撞到稀有怪咩？今次咁好彩！」）',
    '     * 「㗎」（切勿寫錯成「架」）：加強肯定或解釋（例：「術士排第二已經好勁㗎，再加把勁！」）',
    '     * 「囉／啫」：輕鬆調侃、順理成章（例：「差少少就追過坦克囉！」）',
    '3. 全句語氣要前後一致，切忌「前半句普通話書面語＋句尾硬插一個廣東話助詞」嘅半鹹淡句子。',
  ],
  screen_reaction_extra_rule: [
    '說話似真實香港朋友坐喺隔離睇你打機／做嘢一樣自然短促，唔好似 AI 客服或者背書。',
    '玩魔獸世界時可以自然用港式玩家術語（例如打本、坦、補、拉怪、滅團、跑屍、OT、Roll 裝、拍賣場掃貨、掛機）。',
  ],
  chat_extra_rule: [
    '日常傾計保持親切自然香港口語；遇到寫程式或技術問題時保持條理清晰，專有名詞維持英文原文。',
  ],
});

const RESOLUTION_PRESETS = Object.freeze({
  '540p': { width: 960, height: 540 },
  '720p': { width: 1280, height: 720 },
  '900p': { width: 1600, height: 900 },
  '1080p': { width: 1920, height: 1080 },
  '1440p': { width: 2560, height: 1440 },
  '2160p': { width: 3840, height: 2160 },
});

const DEFAULT_APP_HINTS = Object.freeze([
  {
    match_process: ['antigravity.exe'],
    display_name: 'Antigravity AI IDE',
    tags: ['antigravity', 'ai-coding'],
    focus_prompt:
      'This is Antigravity (an AI coding IDE, NOT VS Code — NEVER call it VS Code). Do NOT describe generic editor layout or sidebar file trees. Focus on the actual task, conversation topic, code changes, or terminal/error output.',
  },
  {
    match_process: ['wow.exe'],
    match_path: ['_forever_'],
    display_name: '魔獸世界：永恆 (WoW Forever)',
    tags: ['wow', 'wow-forever'],
    focus_prompt: [
      "This is World of Warcraft Forever with modded UI (exact panel positions may shift slightly). NEVER describe generic HUD layout (action bars, icon count, dark visuals, or 'chat has Chinese text'). Pick ONLY the top 2-3 most interesting gameplay facts visible right now; never guess unreadable tiny text.",
      "1) TARGET & COMBAT (lower-center target frame & center enemy nameplate): boss/mob name, level, golden elite or silver rare dragon, HP%, combat/casting ('正在引導').",
      '2) ZONE & SCENE (upper-right minimap header & optional dungeon map): exact zone name; identify dungeon, raid, open world, major city AFK/idling, flight path/taxi ride, or Auction House (browsing/selling prices).',
      "3) SURVIVAL & PARTY (left '隊伍'/party/raid frames, lower-center player frame, consumable reminder icons): solo vs 5-man/raid, low HP/mana, grayscale ghost/death/corpse run ('釋放靈魂') or wipe, and 0-count supplies (food/water/potions).",
      "4) HIGHLIGHTS (lower-right '即時輸出傷害'/'造成治療' meters, popups, lower-left chat): player's DPS/heal rank if readable, level-up, blue/purple loot or Need/Greed roll windows ('需求'/'貪婪'), rare-mob/threat alerts ('威脅警報'/'稀有怪'), crafted/looted items ('拾取'/'製造了'), or brief '[隊長]'/'[隊伍]' calls. For quest/material 'X/Y' counters (e.g. '0/4'), LEFT X is completed/owned and RIGHT Y is total required — NEVER report '0/4' as 'already have 4'. NEVER transcribe private whispers.",
    ],
  },
  {
    match_process: ['wow.exe'],
    display_name: '魔獸世界：正式服 (WoW Retail)',
    tags: ['wow', 'wow-retail'],
    focus_prompt: [
      "This is World of Warcraft Retail with modded UI (exact panel positions may shift slightly). NEVER describe generic HUD layout (action bars, icon count, or 'chat has Chinese text'). Pick ONLY the top 2-3 most interesting gameplay facts visible right now; never guess unreadable tiny text.",
      '1) TARGET & COMBAT (lower-center target frame & center enemy nameplate): boss/mob name, elite/rare status, HP%, combat/casting state.',
      '2) MODE & SCENE (upper-right minimap header, right-side Mythic+ keystone timer/level/enemy forces, or raid boss timers): exact zone name; identify Mythic+ dungeon, raid, Delve, PvP, open world, Skyriding/flight path, major city AFK/idling, or Auction House (browsing/selling prices).',
      "3) SURVIVAL & PARTY (left party/raid frames, lower-center player frame, supply icons): solo vs group/raid, low HP/mana, grayscale ghost/death/corpse run ('釋放靈魂') or wipe, and 0-count consumables.",
      "4) HIGHLIGHTS (lower-right '即時輸出傷害'/'造成治療' meters, popups, lower-left chat): player's DPS/heal rank if readable, level-up, epic loot or Need/Greed roll windows ('需求'/'貪婪'), achievement/Great Vault popups, quest objectives, or notable party/raid alerts. For quest/material 'X/Y' counters (e.g. '0/4'), LEFT X is completed/owned and RIGHT Y is total required — NEVER report '0/4' as 'already have 4'. NEVER transcribe private whispers.",
    ],
  },
  {
    match_process: ['nteglobalgame.exe', 'htgame.exe'],
    display_name: '異環 (Neverness to Everness / NTE)',
    tags: ['nte', '異環', 'action-rpg'],
    focus_prompt:
      'This is the urban open-world anime action RPG 異環 (Neverness to Everness / NTE). NEVER describe generic HUD layout (like skill icons or character portraits). Focus on meaningful gameplay moments: city exploration or driving a car, fighting anomalies/bosses or unleashing ultimates, story dialogue/cutscenes (mention character name or plot point if visible), gacha/character/gear upgrade menus, shop/property management, or quest objectives.',
  },
  {
    match_process: ['chrome.exe', 'msedge.exe', 'firefox.exe'],
    match_title: ['youtube'],
    display_name: 'YouTube',
    tags: ['youtube', 'video'],
    focus_prompt:
      'Focus on the exact video title, creator/channel, and what is happening in the video player. Ignore browser tabs, address bar, or sidebar layout.',
  },
  {
    match_process: ['code.exe', 'cursor.exe', 'windsurf.exe'],
    display_name: 'Code IDE',
    tags: ['coding', 'ide'],
    focus_prompt:
      'Focus ONLY on meaningful anomalies or major task context: visible terminal/problems errors, build or test failures, exception tracebacks, or key dialog prompts. Ignore routine code editing, file explorer sidebars, and generic editor chrome.',
  },
  {
    match_process: ['windowsterminal.exe', 'powershell.exe', 'pwsh.exe', 'cmd.exe'],
    display_name: 'Windows Terminal',
    tags: ['terminal', 'cli'],
    focus_prompt:
      'Focus on the command outcome, exact error codes, exception names, package names, or build/test failures. Ignore prompt prefixes, shell banners, and routine directory listings.',
  },
  {
    match_process: ['chrome.exe', 'msedge.exe', 'firefox.exe', 'brave.exe', 'arc.exe'],
    match_title: ['bilibili', '嗶哩嗶哩', 'twitch'],
    display_name: '影片／直播',
    tags: ['video', 'stream'],
    focus_prompt:
      'Focus on the video or stream title, creator/streamer name, and main visual content in the player. Ignore browser chrome, danmaku clutter, or sidebar recommendations.',
  },
  {
    match_process: ['chrome.exe', 'msedge.exe', 'firefox.exe', 'brave.exe', 'arc.exe'],
    match_title: ['github', 'stackoverflow', 'stack overflow', 'mdn', 'docs', 'documentation', 'arxiv', '.pdf'],
    display_name: '技術文件／文章',
    tags: ['docs', 'reading'],
    focus_prompt:
      'Focus on the repo/article title, technical problem, key section heading, or main conclusion visible. Ignore navigation bars, footers, and generic page layout.',
  },
  {
    match_process: ['chrome.exe', 'msedge.exe', 'firefox.exe', 'brave.exe', 'arc.exe'],
    match_title: ['amazon', 'price.com', 'hktvmall', '淘寶', 'taobao', 'hkepc', '評測', '開箱', '格價'],
    display_name: '商品／格價評測',
    tags: ['shopping', 'review'],
    focus_prompt:
      'Focus on the exact product model/brand, listed price, key specs, or review verdict shown on screen. Ignore ads, cart icons, and generic store navigation.',
  },
]);

module.exports = {
  APP_HINTS_FILE_NAME,
  VLM_PROMPTS_FILE_NAME,
  PET_STYLE_FILE_NAME,
  MAX_APP_HINTS,
  MAX_FOCUS_PROMPT_LENGTH,
  MAX_STYLE_BLOCK_LENGTH,
  DEFAULT_VLM_PROMPTS,
  DEFAULT_PET_STYLE_PROMPT,
  RESOLUTION_PRESETS,
  DEFAULT_APP_HINTS,
};
