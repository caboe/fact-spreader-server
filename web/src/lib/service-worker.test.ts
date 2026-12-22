import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const source = readFileSync(new URL('../service-worker.ts', import.meta.url), 'utf8');
const layout = readFileSync(new URL('../routes/+layout.svelte', import.meta.url), 'utf8');

describe('service-worker cache policy', () => {
  it('names the app-shell cache after the build, so a rebuild drops the old chunks', () => {
    // Regression: the fixed fs-shell-v1 cache outlived a rebuild and kept serving its old
    // module graph, which then imported a removed chunk.
    expect(source).toContain("import { version } from '$service-worker';");
    expect(source).toContain('const CACHE = `fs-shell-${version}`;');
    expect(source).toContain("keys.filter((key) => key !== CACHE)");
  });

  it('fetches an asset from the network before falling back to the cache', () => {
    // Regression: cache-first returned old hashed modules long after the server had
    // replaced them, so a normal reload could not recover from a deploy.
    expect(source).not.toContain('return cached ?? network');
    expect(/const response = await fetch\(request\);/.test(source)).toBe(true);
    expect(/catch \{\s*return \(await cache\.match\(request\)\) \?\? Response\.error\(\);/.test(source)).toBe(true);
    expect(source.indexOf('await fetch(request)')).toBeLessThan(source.indexOf('await cache.match(request)'));
  });

  it('registers SvelteKit’s generated service-worker.js, not the removed public sw.js', () => {
    expect(layout).toContain("navigator.serviceWorker.register('/service-worker.js')");
    expect(layout).not.toContain("register('/sw.js')");
  });
});
