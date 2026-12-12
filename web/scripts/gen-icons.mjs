// Render the PWA and favicon PNGs from the authoritative logo mark.
// Run from web/: pnpm gen:icons
// The logo keeps its original colors (design requirements §6); the background is the new
// page canvas so the mark stays visible on light and dark system chrome.
import { readFile } from 'node:fs/promises';
import { chromium } from '@playwright/test';

const logo = await readFile(new URL('../static/brand/Fact-Spreader_Logo_RGB-Haken.svg', import.meta.url), 'utf8');
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 512, height: 512 } });

async function render(name, size, ratio) {
  const mark = Math.round(size * ratio);
  await page.setViewportSize({ width: size, height: size });
  await page.setContent(
    '<!doctype html><style>html,body{margin:0}body{width:' +
      size +
      'px;height:' +
      size +
      'px;background:#e9f0f2;display:grid;place-items:center}div{width:' +
      mark +
      'px;height:' +
      mark +
      'px}svg{display:block;width:100%;height:100%}</style><div>' +
      logo.replace(/<svg /, '<svg style="width:100%;height:100%" ') +
      '</div>',
  );
  await page.screenshot({
    path: 'static/icons/' + name,
    animations: 'disabled',
    clip: { x: 0, y: 0, width: size, height: size },
  });
  console.log(name, size + 'x' + size);
}

await render('icon-192.png', 192, 0.72);
await render('icon-512.png', 512, 0.72);
await render('maskable-512.png', 512, 0.54);
await render('apple-touch-icon.png', 180, 0.72);
await render('favicon-32.png', 32, 0.86);
await browser.close();
