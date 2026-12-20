const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');

const DEFAULT_SIDECAR_HOST = '127.0.0.1';
const DEFAULT_SIDECAR_PORT = 8766;

function resolveSidecarDir() {
  const candidates = [
    process.env.GPU_VISION_SIDECAR_DIR,
    process.resourcesPath ? path.join(process.resourcesPath, 'sidecar') : '',
    path.join(__dirname, 'sidecar'),
  ].filter(Boolean);

  for (const dir of candidates) {
    try {
      const serverPy = path.join(dir, 'server.py');
      if (fs.existsSync(serverPy)) {
        return dir;
      }
    } catch {
      // ignore invalid paths
    }
  }
  return null;
}

function resolvePythonExecutable(sidecarDir, workspaceDir = '') {
  const extVenvDir = workspaceDir ? path.join(workspaceDir, 'sidecar-venv') : '';
  const legacyVenvDir = path.join(os.homedir(), 'Workspace', 'gemini-pet-bff', 'sidecar', '.venv');
  const candidates = process.platform === 'win32'
    ? [
        process.env.GPU_VISION_PYTHON,
        path.join(sidecarDir, '.venv', 'Scripts', 'python.exe'),
        path.join(sidecarDir, 'venv', 'Scripts', 'python.exe'),
        extVenvDir ? path.join(extVenvDir, 'Scripts', 'python.exe') : '',
        path.join(legacyVenvDir, 'Scripts', 'python.exe'),
        'python',
      ]
    : [
        process.env.GPU_VISION_PYTHON,
        path.join(sidecarDir, '.venv', 'bin', 'python'),
        path.join(sidecarDir, 'venv', 'bin', 'python'),
        extVenvDir ? path.join(extVenvDir, 'bin', 'python') : '',
        path.join(legacyVenvDir, 'bin', 'python'),
        'python3',
      ];

  for (const exe of candidates.filter(Boolean)) {
    if (exe === 'python' || exe === 'python3') return exe;
    try {
      if (fs.existsSync(exe)) return exe;
    } catch {
      // continue
    }
  }
  return process.platform === 'win32' ? 'python' : 'python3';
}

function createGpuVisionSidecar(options = {}) {
  const host = options.host || DEFAULT_SIDECAR_HOST;
  const port = Number(options.port) || DEFAULT_SIDECAR_PORT;
  const getAppHintsFilePath = typeof options.getAppHintsFilePath === 'function' ? options.getAppHintsFilePath : null;
  const getVlmPromptsFilePath = typeof options.getVlmPromptsFilePath === 'function' ? options.getVlmPromptsFilePath : null;
  const getWorkspaceDir = typeof options.getWorkspaceDir === 'function' ? options.getWorkspaceDir : null;
  const baseUrl = `http://${host}:${port}`;

  let childProc = null;
  let startPromise = null;
  let lastError = '';

  async function isHealthy(timeoutMs = 900) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await fetch(`${baseUrl}/health`, { signal: controller.signal });
      if (!res.ok) return false;
      const data = await res.json().catch(() => null);
      return Boolean(data && data.ok);
    } catch {
      return false;
    } finally {
      clearTimeout(timer);
    }
  }

  async function ensureRunning() {
    if (await isHealthy(700)) {
      return { ok: true, baseUrl };
    }
    if (startPromise) {
      return startPromise;
    }

    startPromise = (async () => {
      const sidecarDir = resolveSidecarDir();
      if (!sidecarDir) {
        lastError = '找不到 GPU Vision Sidecar（server.py）';
        return { ok: false, error: lastError };
      }

      const hintsFilePath = getAppHintsFilePath ? String(getAppHintsFilePath() || '').trim() : '';
      const vlmPromptsFilePath = getVlmPromptsFilePath ? String(getVlmPromptsFilePath() || '').trim() : '';
      const workspaceDir = getWorkspaceDir
        ? String(getWorkspaceDir() || '').trim()
        : (hintsFilePath ? path.dirname(hintsFilePath) : '');
      const pythonExe = resolvePythonExecutable(sidecarDir, workspaceDir);
      const args = ['server.py', '--parent-pid', String(process.pid), '--port', String(port)];
      if (hintsFilePath) {
        args.push('--app-hints-file', hintsFilePath);
      }
      if (vlmPromptsFilePath) {
        args.push('--vlm-prompts-file', vlmPromptsFilePath);
      }
      if (workspaceDir) {
        args.push('--workspace-dir', workspaceDir);
      }
      const spawnEnv = {
        ...process.env,
        OPENCV_OPENCL_DEVICE: 'disabled',
        OMP_NUM_THREADS: '2',
        OPENBLAS_NUM_THREADS: '2',
        MKL_NUM_THREADS: '2',
        ...(hintsFilePath ? { VISION_APP_HINTS_FILE: hintsFilePath } : {}),
        ...(vlmPromptsFilePath ? { VISION_VLM_PROMPTS_FILE: vlmPromptsFilePath } : {}),
        ...(workspaceDir ? { VISION_WORKSPACE_DIR: workspaceDir } : {}),
      };

      try {
        const proc = spawn(pythonExe, args, {
          cwd: sidecarDir,
          env: spawnEnv,
          windowsHide: true,
          stdio: ['ignore', 'ignore', 'pipe'],
        });
        try {
          if (proc.pid && os.constants && os.constants.priority) {
            os.setPriority(proc.pid, os.constants.priority.PRIORITY_BELOW_NORMAL);
          }
        } catch {
          // ignore if OS denies priority change
        }
        childProc = proc;
        let stderrBuf = '';

        if (proc.stderr) {
          proc.stderr.on('data', (chunk) => {
            stderrBuf = (stderrBuf + String(chunk)).slice(-1000);
          });
        }

        proc.on('exit', () => {
          if (childProc === proc) {
            childProc = null;
          }
        });

        proc.on('error', (err) => {
          lastError = err ? err.message : 'spawn error';
          if (childProc === proc) {
            childProc = null;
          }
        });

        // Wait up to 8s for HTTP health endpoint to come online
        const deadline = Date.now() + 8000;
        while (Date.now() < deadline) {
          if (!childProc || childProc.exitCode !== null) {
            lastError = stderrBuf.trim() || 'GPU Vision Sidecar 啟動後立即退出';
            return { ok: false, error: lastError };
          }
          if (await isHealthy(500)) {
            lastError = '';
            return { ok: true, baseUrl };
          }
          await new Promise((r) => setTimeout(r, 180));
        }

        lastError = 'GPU Vision Sidecar 啟動逾時（超過 8 秒）';
        stop();
        return { ok: false, error: lastError };
      } catch (err) {
        lastError = err instanceof Error ? err.message : String(err);
        return { ok: false, error: lastError };
      }
    })();

    try {
      return await startPromise;
    } finally {
      startPromise = null;
    }
  }

  async function postJson(endpointPath, body, timeoutMs = 25000) {
    const ready = await ensureRunning();
    if (!ready.ok) {
      return { ok: false, sidecarUnavailable: true, error: ready.error };
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await fetch(`${baseUrl}${endpointPath}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify(body || {}),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data) {
        return {
          ok: false,
          sidecarUnavailable: res.status >= 500,
          error: (data && data.error) || `HTTP ${res.status}`,
        };
      }
      return data;
    } catch (err) {
      return {
        ok: false,
        sidecarUnavailable: true,
        error: err && err.name === 'AbortError' ? 'GPU Vision Sidecar 回應逾時' : (err?.message || String(err)),
      };
    } finally {
      clearTimeout(timer);
    }
  }

  function stop() {
    const proc = childProc;
    childProc = null;

    // Best-effort graceful HTTP shutdown
    try {
      const controller = new AbortController();
      setTimeout(() => controller.abort(), 500);
      fetch(`${baseUrl}/v1/vision/shutdown`, { method: 'POST', signal: controller.signal }).catch(() => {});
    } catch {
      // ignore
    }

    if (proc && proc.exitCode === null) {
      try {
        proc.kill();
      } catch {
        // ignore
      }
    }
  }

  function getInfo() {
    const dir = resolveSidecarDir();
    return {
      available: Boolean(dir),
      running: Boolean(childProc && childProc.exitCode === null),
      sidecarDir: dir || '',
      baseUrl,
      lastError,
    };
  }

  return {
    ensureRunning,
    isHealthy,
    postJson,
    stop,
    getInfo,
  };
}

module.exports = {
  createGpuVisionSidecar,
};
