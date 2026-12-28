import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const SIDECAR_DIR = path.join(ROOT, 'sidecar');
const DEFAULT_YAML = path.join(SIDECAR_DIR, 'config', 'vision_settings.default.yaml');
const SKIP_DIRS = new Set(['.venv', 'venv', '__pycache__', '.git', 'node_modules', 'dist']);

function fail(message) {
  console.error(`[check-sidecar] FAIL: ${message}`);
  process.exitCode = 1;
}

function collectPyFiles(dir, acc = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (SKIP_DIRS.has(entry.name)) continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      collectPyFiles(full, acc);
    } else if (entry.isFile() && entry.name.endsWith('.py')) {
      acc.push(full);
    }
  }
  return acc.sort();
}

function findRunnablePython() {
  const candidates = process.platform === 'win32'
    ? [
        process.env.GPU_VISION_PYTHON,
        path.join(SIDECAR_DIR, '.venv', 'Scripts', 'python.exe'),
        path.join(SIDECAR_DIR, 'venv', 'Scripts', 'python.exe'),
        path.join(os.homedir(), 'Documents', 'GeminiPetWorkspace', 'sidecar-venv', 'Scripts', 'python.exe'),
        path.resolve(ROOT, '..', 'gemini-pet-bff', 'sidecar', '.venv', 'Scripts', 'python.exe'),
        'py',
        'python',
        'python3',
      ]
    : [
        process.env.GPU_VISION_PYTHON,
        path.join(SIDECAR_DIR, '.venv', 'bin', 'python'),
        path.join(SIDECAR_DIR, 'venv', 'bin', 'python'),
        'python3',
        'python',
      ];

  for (const exe of candidates.filter(Boolean)) {
    const isBare = !exe.includes(path.sep) && !exe.includes('/');
    if (!isBare && !fs.existsSync(exe)) continue;
    try {
      const out = execFileSync(exe, ['-c', 'import sys; print(sys.version_info[0])'], {
        stdio: 'pipe',
        timeout: 5000,
      });
      if (String(out).trim().startsWith('3')) {
        return exe;
      }
    } catch {
      // try next candidate
    }
  }
  return null;
}

function checkYamlBasic(yamlPath) {
  if (!fs.existsSync(yamlPath)) {
    fail(`Missing default YAML template: ${path.relative(ROOT, yamlPath)}`);
    return;
  }
  const text = fs.readFileSync(yamlPath, 'utf8');
  for (const section of ['server:', 'capture:', 'privacy:', 'vlm:', 'app_hints:']) {
    if (!new RegExp(`^${section}`, 'm').test(text)) {
      fail(`Missing required top-level section "${section}" in vision_settings.default.yaml`);
    }
  }
  console.log('[check-sidecar] OK vision_settings.default.yaml required sections present');
}

function main() {
  checkYamlBasic(DEFAULT_YAML);
  const pyFiles = collectPyFiles(SIDECAR_DIR);
  console.log(`[check-sidecar] Found ${pyFiles.length} Python source files under sidecar/`);

  const pyExe = findRunnablePython();
  if (!pyExe) {
    console.warn('[check-sidecar] SKIP: No runnable Python 3 interpreter found/accessible in this environment; skipping py_compile & PyYAML parse.');
    if (process.exitCode) process.exit(process.exitCode);
    return;
  }

  console.log(`[check-sidecar] Using Python: ${pyExe}`);
  const pyCacheTmp = path.join(os.tmpdir(), `gemini-pet-pycache-${process.pid}`);
  try {
    execFileSync(
      pyExe,
      ['-m', 'py_compile', ...pyFiles],
      {
        stdio: 'pipe',
        env: { ...process.env, PYTHONPYCACHEPREFIX: pyCacheTmp },
        timeout: 30000,
      }
    );
    console.log(`[check-sidecar] OK py_compile passed for ${pyFiles.length} files`);
  } catch (err) {
    const stderr = err && err.stderr ? String(err.stderr).trim() : String(err);
    fail(`Python syntax error:\n${stderr}`);
  } finally {
    try {
      fs.rmSync(pyCacheTmp, { recursive: true, force: true });
    } catch {
      // ignore cleanup errors
    }
  }

  try {
    execFileSync(
      pyExe,
      [
        '-c',
        'import sys, yaml; data = yaml.safe_load(open(sys.argv[1], encoding="utf-8")); assert isinstance(data, dict)',
        DEFAULT_YAML,
      ],
      { stdio: 'pipe', timeout: 10000 }
    );
    console.log('[check-sidecar] OK PyYAML parsed vision_settings.default.yaml');
  } catch (err) {
    const stderr = err && err.stderr ? String(err.stderr).trim() : String(err);
    if (stderr.includes('ModuleNotFoundError') && stderr.includes('yaml')) {
      console.warn('[check-sidecar] SKIP: PyYAML not installed in selected interpreter.');
    } else {
      fail(`YAML parse failed:\n${stderr}`);
    }
  }

  if (process.exitCode) {
    process.exit(process.exitCode);
  }
  console.log('[check-sidecar] All sidecar checks passed.');
}

main();
