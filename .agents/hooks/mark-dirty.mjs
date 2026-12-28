import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..').toLowerCase();

function getFlagPath(conversationId) {
  const safeId = String(conversationId || 'default').replace(/[^A-Za-z0-9_-]/g, '_');
  return path.join(os.tmpdir(), `gemini-pet-desktop-dirty-${safeId}.flag`);
}

function main() {
  try {
    const raw = fs.readFileSync(0, 'utf8');
    if (!raw.trim()) return process.stdout.write('{}');
    const payload = JSON.parse(raw);
    if (payload && payload.error) return process.stdout.write('{}');
    const args = (payload && payload.toolCall && payload.toolCall.args) || {};
    const targetPath = String(args.Path || args.path || '');
    if (!targetPath) return process.stdout.write('{}');

    const resolved = path.resolve(targetPath).toLowerCase();
    if (resolved.startsWith(REPO_ROOT + path.sep)) {
      fs.writeFileSync(getFlagPath(payload.conversationId), new Date().toISOString(), 'utf8');
    }
    process.stdout.write('{}');
  } catch {
    process.stdout.write('{}');
  }
}

main();
