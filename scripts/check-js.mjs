import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function fail(message) {
  console.error(`[check-js] FAIL: ${message}`);
  process.exitCode = 1;
}

function collectDirRecursive(dir, targets) {
  if (!fs.existsSync(dir)) return;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      collectDirRecursive(fullPath, targets);
    } else if (entry.isFile() && (entry.name.endsWith('.js') || entry.name.endsWith('.mjs'))) {
      targets.push(fullPath);
    }
  }
}

function collectFiles() {
  const targets = [];
  for (const entry of fs.readdirSync(ROOT, { withFileTypes: true })) {
    if (entry.isFile() && (entry.name.endsWith('.js') || entry.name.endsWith('.mjs'))) {
      targets.push(path.join(ROOT, entry.name));
    }
  }
  collectDirRecursive(path.join(ROOT, 'lib'), targets);
  const scriptsDir = path.join(ROOT, 'scripts');
  if (fs.existsSync(scriptsDir)) {
    for (const entry of fs.readdirSync(scriptsDir, { withFileTypes: true })) {
      if (entry.isFile() && (entry.name.endsWith('.js') || entry.name.endsWith('.mjs'))) {
        targets.push(path.join(scriptsDir, entry.name));
      }
    }
  }
  return targets.sort();
}

function main() {
  const files = collectFiles();
  if (files.length === 0) {
    fail('No JS/MJS files found to check.');
    return;
  }
  for (const file of files) {
    const rel = path.relative(ROOT, file);
    try {
      execFileSync(process.execPath, ['--check', file], { stdio: 'pipe' });
      console.log(`[check-js] OK ${rel}`);
    } catch (err) {
      const stderr = err && err.stderr ? String(err.stderr).trim() : String(err);
      fail(`Syntax error in ${rel}:\n${stderr}`);
    }
  }
  if (process.exitCode) {
    process.exit(process.exitCode);
  }
  console.log(`[check-js] Checked ${files.length} JS/MJS files with zero syntax errors.`);
}

main();
