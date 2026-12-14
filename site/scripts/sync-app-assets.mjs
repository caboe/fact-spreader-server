// Copy the application's authoritative brand assets into the site build.
//
// The handbook follows the same design system as the web application. The fonts and the
// logo mark are maintained once, under web/static/, and copied here before every dev run,
// check and build instead of being committed a second time. The destinations are
// gitignored; never edit them.
import { cp, mkdir, readdir, rm } from 'node:fs/promises';

const webStatic = new URL('../../web/static/', import.meta.url);
const fontSource = new URL('fonts/', webStatic);
const logoSource = new URL('brand/Fact-Spreader_Logo_RGB-Haken.svg', webStatic);

const fontTarget = new URL('../src/fonts/', import.meta.url);
const licenseTarget = new URL('../public/fonts/', import.meta.url);
const logoTarget = new URL('../src/assets/fact-spreader-logo.svg', import.meta.url);

let fonts;
try {
  fonts = (await readdir(fontSource)).filter((name) => name.endsWith('.woff2')).sort();
} catch {
  console.error('site: web/static/fonts/ is missing; run the sync from the repository root');
  process.exit(1);
}
if (fonts.length === 0) {
  console.error('site: web/static/fonts/ contains no WOFF2 files');
  process.exit(1);
}

await rm(fontTarget, { recursive: true, force: true });
await rm(licenseTarget, { recursive: true, force: true });
await mkdir(fontTarget, { recursive: true });
await mkdir(licenseTarget, { recursive: true });
await mkdir(new URL('../src/assets/', import.meta.url), { recursive: true });

for (const name of fonts) {
  await cp(new URL(name, fontSource), new URL(name, fontTarget));
}
for (const name of await readdir(fontSource)) {
  if (name.endsWith('.txt')) await cp(new URL(name, fontSource), new URL(name, licenseTarget));
}
await cp(logoSource, logoTarget);

console.log(`site: synced ${fonts.length} WOFF2 files and the logo from web/static/`);
