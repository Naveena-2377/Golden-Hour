// Guard: this build never dials. No tel: link may exist anywhere in the helper source (DESIGN_SPEC section 6).
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, it, expect } from 'vitest';

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.(tsx?|jsx?|css|html|json)$/.test(name)) out.push(p);
  }
  return out;
}

describe('no tel: links in the helper source', () => {
  it('grep of src/ and index.html finds no tel: scheme', () => {
    const files = [...walk(fileURLToPath(new URL('../src', import.meta.url))), fileURLToPath(new URL('../index.html', import.meta.url))];
    const hits: string[] = [];
    for (const f of files) {
      readFileSync(f, 'utf8').split('\n').forEach((line, i) => { if (/\btel:/i.test(line)) hits.push(`${f}:${i + 1}`); });
    }
    expect(files.length).toBeGreaterThan(10);
    expect(hits).toEqual([]);
  });
});
