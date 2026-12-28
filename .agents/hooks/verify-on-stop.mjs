import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');

function emit(obj) {
  process.stdout.write(JSON.stringify(obj));
}

function getFlagPath(conversationId) {
  const safeId = String(conversationId || 'default').replace(/[^A-Za-z0-9_-]/g, '_');
  return path.join(os.tmpdir(), `gemini-pet-desktop-dirty-${safeId}.flag`);
}

function runCheck(cmd, args, label) {
  try {
    execFileSync(cmd, args, { cwd: REPO_ROOT, stdio: 'pipe', timeout: 25000 });
    return null;
  } catch (err) {
    const out = `${err && err.stdout ? String(err.stdout) : ''}\n${err && err.stderr ? String(err.stderr) : ''}`.trim();
    return `${label} failed:\n${out.slice(0, 1200)}`;
  }
}

function main() {
  try {
    const raw = fs.readFileSync(0, 'utf8');
    if (!raw.trim()) return emit({ decision: 'allow' });
    const payload = JSON.parse(raw);

    if (payload.continuationActive || payload.terminationReason !== 'NO_TOOL_CALL') {
      return emit({ decision: 'allow' });
    }

    const flagPath = getFlagPath(payload.conversationId);
    if (!fs.existsSync(flagPath)) {
      return emit({ decision: 'allow' });
    }
    try {
      fs.unlinkSync(flagPath);
    } catch {
      // ignore cleanup errors
    }

    const failures = [];
    for (const script of ['check-js.mjs', 'check-contracts.mjs', 'check-sidecar.mjs']) {
      const scriptPath = path.join(REPO_ROOT, 'scripts', script);
      if (!fs.existsSync(scriptPath)) continue;
      const f = runCheck(process.execPath, [scriptPath], script);
      if (f) failures.push(f);
    }

    if (failures.length > 0) {
      return emit({
        decision: 'continue',
        reason: `gemini-pet-desktop checks failed after your edits. Please fix before finishing:\n\n${failures.join('\n\n')}`,
      });
    }
    emit({ decision: 'allow' });
  } catch {
    emit({ decision: 'allow' });
  }
}

main();
