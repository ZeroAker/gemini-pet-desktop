import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const MAIN_JS = path.join(ROOT, 'main.js');
const PRELOAD_JS = path.join(ROOT, 'preload.js');
const VISION_SVC_JS = path.join(ROOT, 'screen-vision-service.js');
const SIDECAR_SERVER_PY = path.join(ROOT, 'sidecar', 'server.py');
const BFF_DTS = path.resolve(ROOT, '..', 'gemini-pet-bff', 'src', 'types', 'electron-pet.d.ts');

function fail(message) {
  console.error(`[check-contracts] FAIL: ${message}`);
  process.exitCode = 1;
}

function warn(message) {
  console.warn(`[check-contracts] WARN: ${message}`);
}

function parseDesktopControlFlag(text, label) {
  const m = text.match(/const\s+DESKTOP_CONTROL_ENABLED\s*=\s*(true|false)\s*;/);
  if (!m) {
    fail(`Missing DESKTOP_CONTROL_ENABLED flag in ${label}`);
    return null;
  }
  return m[1] === 'true';
}

function parsePreload(text) {
  const exposeMatch = text.match(/contextBridge\.exposeInMainWorld\(\s*['"]electronPet['"]\s*,\s*\{([\s\S]*)\}\s*\);/);
  if (!exposeMatch) {
    throw new Error('Could not parse contextBridge.exposeInMainWorld("electronPet", ...) in preload.js');
  }
  const body = exposeMatch[1];
  const gatedStart = body.indexOf('DESKTOP_CONTROL_ENABLED');
  const alwaysPart = gatedStart >= 0 ? body.slice(0, gatedStart) : body;
  const gatedPart = gatedStart >= 0 ? body.slice(gatedStart) : '';

  const keyRe = /^\s{2,8}([A-Za-z_][A-Za-z0-9_]*)\s*:/gm;
  const alwaysKeys = new Set();
  let m;
  while ((m = keyRe.exec(alwaysPart)) !== null) {
    alwaysKeys.add(m[1]);
  }
  const gatedKeys = new Set();
  const gatedKeyRe = /^\s{4,12}([A-Za-z_][A-Za-z0-9_]*)\s*:/gm;
  while ((m = gatedKeyRe.exec(gatedPart)) !== null) {
    gatedKeys.add(m[1]);
  }

  const invokeOrSend = new Set();
  const ipcCallRe = /ipcRenderer\.(invoke|send)\(\s*['"]([^'"]+)['"]/g;
  while ((m = ipcCallRe.exec(body)) !== null) {
    invokeOrSend.add(m[2]);
  }
  const subscribed = new Set();
  const subRe = /subscribeChannel\(\s*['"]([^'"]+)['"]/g;
  while ((m = subRe.exec(body)) !== null) {
    subscribed.add(m[1]);
  }
  return { alwaysKeys, gatedKeys, invokeOrSend, subscribed };
}

function parseMainIpc(text) {
  const handlers = new Set();
  const handleRe = /ipcMain\.(handle|on)\(\s*['"]([^'"]+)['"]/g;
  let m;
  while ((m = handleRe.exec(text)) !== null) {
    handlers.add(m[2]);
  }
  const sent = new Set();
  const sendRe = /webContents\.send\(\s*['"]([^'"]+)['"]/g;
  while ((m = sendRe.exec(text)) !== null) {
    sent.add(m[1]);
  }
  return { handlers, sent };
}

function parseElectronPetInterface(dtsText) {
  const idx = dtsText.indexOf('export interface ElectronPetBridge');
  if (idx < 0) {
    throw new Error('Could not find export interface ElectronPetBridge in electron-pet.d.ts');
  }
  const openBrace = dtsText.indexOf('{', idx);
  let depth = 0;
  let closeBrace = -1;
  for (let i = openBrace; i < dtsText.length; i += 1) {
    if (dtsText[i] === '{') depth += 1;
    else if (dtsText[i] === '}') {
      depth -= 1;
      if (depth === 0) {
        closeBrace = i;
        break;
      }
    }
  }
  if (closeBrace < 0) {
    throw new Error('Unclosed ElectronPetBridge interface block');
  }
  const block = dtsText.slice(openBrace + 1, closeBrace);
  const props = new Map();
  let nestedDepth = 0;
  for (const line of block.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (nestedDepth === 0) {
      const m = trimmed.match(/^([A-Za-z_][A-Za-z0-9_]*)(\?)?\s*:/);
      if (m) {
        props.set(m[1], { optional: Boolean(m[2]) });
      }
    }
    for (const ch of line) {
      if (ch === '{') nestedDepth += 1;
      else if (ch === '}') nestedDepth = Math.max(0, nestedDepth - 1);
    }
  }
  return props;
}

function parseSidecarRoutes(serverText) {
  const exact = new Set();
  const prefixes = [];
  const routeRe = /["'](\/v1\/[^"']+)["']/g;
  let m;
  while ((m = routeRe.exec(serverText)) !== null) {
    const r = m[1];
    if (r.endsWith('/')) {
      prefixes.push(r);
    } else {
      exact.add(r);
    }
  }
  return { exact, prefixes };
}

function checkVisionServiceRoutes(serverText, visionSvcText) {
  const { exact, prefixes } = parseSidecarRoutes(serverText);
  const used = new Set();
  const usedRe = /['"`](?:[^'"`]*?)(\/v1\/vision\/[a-z0-9/_-]+)(?:[?'"`]|$)/gi;
  let m;
  while ((m = usedRe.exec(visionSvcText)) !== null) {
    const route = m[1];
    if (route.endsWith('/')) continue;
    used.add(route);
  }
  let matched = 0;
  for (const route of [...used].sort()) {
    const isMatch = exact.has(route) || prefixes.some((p) => route.startsWith(p));
    if (!isMatch) {
      fail(`screen-vision-service.js calls unknown sidecar route: ${route}`);
    } else {
      matched += 1;
    }
  }
  console.log(`[check-contracts] OK sidecar routes matched: ${matched}/${used.size}`);
}

function main() {
  const mainText = fs.readFileSync(MAIN_JS, 'utf8');
  const preloadText = fs.readFileSync(PRELOAD_JS, 'utf8');

  const mainFlag = parseDesktopControlFlag(mainText, 'main.js');
  const preloadFlag = parseDesktopControlFlag(preloadText, 'preload.js');
  if (mainFlag !== null && preloadFlag !== null) {
    if (mainFlag !== preloadFlag) {
      fail(`DESKTOP_CONTROL_ENABLED mismatch: main.js=${mainFlag} vs preload.js=${preloadFlag}`);
    } else {
      console.log(`[check-contracts] OK DESKTOP_CONTROL_ENABLED synced: ${mainFlag}`);
    }
  }

  const preload = parsePreload(preloadText);
  const mainIpc = parseMainIpc(mainText);

  for (const ch of [...preload.invokeOrSend].sort()) {
    if (!mainIpc.handlers.has(ch)) {
      fail(`preload.js invokes/sends IPC "${ch}" with no matching ipcMain handler in main.js`);
    }
  }
  for (const ch of [...preload.subscribed].sort()) {
    if (!mainIpc.sent.has(ch)) {
      warn(`preload.js subscribes to "${ch}" but no webContents.send("${ch}") literal was found in main.js`);
    }
  }
  console.log(
    `[check-contracts] OK IPC check: ${preload.invokeOrSend.size} invoke/send channels, ${preload.subscribed.size} event channels`
  );

  if (fs.existsSync(BFF_DTS)) {
    const dtsProps = parseElectronPetInterface(fs.readFileSync(BFF_DTS, 'utf8'));
    const allPreloadKeys = new Set([...preload.alwaysKeys, ...preload.gatedKeys]);

    for (const key of [...allPreloadKeys].sort()) {
      const info = dtsProps.get(key);
      if (!info) {
        fail(`preload.js exposes "${key}" but ElectronPetBridge in gemini-pet-bff/src/types/electron-pet.d.ts does not declare it`);
      } else if (preload.gatedKeys.has(key) && !info.optional) {
        fail(`Gated preload key "${key}" (behind DESKTOP_CONTROL_ENABLED) must be optional (?) in ElectronPetBridge`);
      }
    }
    for (const key of [...dtsProps.keys()].sort()) {
      if (!allPreloadKeys.has(key)) {
        warn(`ElectronPetBridge declares "${key}" which was not found in preload.js`);
      }
    }
    console.log(
      `[check-contracts] OK electron-pet.d.ts sync: ${allPreloadKeys.size} preload keys checked (${preload.gatedKeys.size} gated)`
    );
  } else {
    warn(`Sibling BFF type file not found, skipping d.ts sync: ${BFF_DTS}`);
  }

  if (fs.existsSync(SIDECAR_SERVER_PY) && fs.existsSync(VISION_SVC_JS)) {
    checkVisionServiceRoutes(
      fs.readFileSync(SIDECAR_SERVER_PY, 'utf8'),
      fs.readFileSync(VISION_SVC_JS, 'utf8')
    );
  }

  if (process.exitCode) {
    process.exit(process.exitCode);
  }
  console.log('[check-contracts] All contract checks passed.');
}

main();
