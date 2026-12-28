import fs from 'node:fs';

const FORBIDDEN_PATTERNS = [
  { label: '.git/', re: /(^|[\\/])\.git([\\/]|$)/i },
  { label: 'node_modules/', re: /(^|[\\/])node_modules([\\/]|$)/i },
  { label: '__pycache__/', re: /(^|[\\/])__pycache__([\\/]|$)/i },
  { label: 'sidecar/.venv/ or venv/', re: /(^|[\\/])sidecar[\\/](\.venv|venv)([\\/]|$)/i },
  { label: 'dist/', re: /(^|[\\/])gemini-pet-desktop[\\/]dist([\\/]|$)/i },
  { label: '.env* / .dev.vars*', re: /(^|[\\/])\.(env|dev\.vars)(\.[^\\/]*)?$/i },
  { label: 'package-lock.json', re: /(^|[\\/])package-lock\.json$/i },
];

function emit(obj) {
  process.stdout.write(JSON.stringify(obj));
}

function main() {
  try {
    const raw = fs.readFileSync(0, 'utf8');
    if (!raw.trim()) return emit({ decision: 'allow' });
    const payload = JSON.parse(raw);
    const args = (payload && payload.toolCall && payload.toolCall.args) || {};
    const targetPath = String(args.Path || args.path || '');
    if (!targetPath) return emit({ decision: 'allow' });

    for (const rule of FORBIDDEN_PATTERNS) {
      if (rule.re.test(targetPath)) {
        return emit({
          decision: 'deny',
          reason: `Blocked by GEMINI.md policy: do not read or write ${rule.label} (${targetPath}).`,
        });
      }
    }
    emit({ decision: 'allow' });
  } catch {
    emit({ decision: 'allow' });
  }
}

main();
