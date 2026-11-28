// Loads index.html in headless Chromium from a local static server and fails on page errors
// or console errors. Outside requests (weather, avalanche, fonts) are blocked so the check is
// offline and repeatable; the network errors that causes are ignored.
// Run: node tests/smoke.js   (needs the playwright package and its Chromium)
const http = require('http'), fs = require('fs'), path = require('path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '..');
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.json': 'application/json', '.webmanifest': 'application/manifest+json',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.svg': 'image/svg+xml', '.css': 'text/css' };

const server = http.createServer((req, res) => {
  let p = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  if (p.endsWith('/')) p += 'index.html';
  const file = path.join(root, p);
  if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream' });
  fs.createReadStream(file).pipe(res);
});

(async () => {
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${server.address().port}/`;
  const problems = [];
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.route('**/*', route => route.request().url().startsWith(base) ? route.continue() : route.abort());
    page.on('pageerror', e => problems.push(`page error: ${e.message}`));
    page.on('console', msg => {
      if (msg.type() !== 'error') return;
      const t = msg.text();
      if (/Failed to load resource|net::ERR_FAILED|ERR_INTERNET_DISCONNECTED/.test(t)) return;   // blocked outside requests
      problems.push(`console error: ${t}`);
    });
    page.on('requestfailed', r => { if (r.url().startsWith(base)) problems.push(`local request failed: ${r.url()}`); });
    page.on('response', r => { if (r.url().startsWith(base) && r.status() >= 400) problems.push(`HTTP ${r.status()}: ${r.url()}`); });

    const snowLoaded = page.waitForResponse(r => r.url().startsWith(base + 'snow-report.json'), { timeout: 15000 });
    await page.goto(base + 'index.html', { waitUntil: 'load' });
    const snow = await snowLoaded;
    if (!snow.ok()) problems.push(`snow-report.json returned ${snow.status()}`);
    await page.waitForTimeout(2000);   // let start-up renders and the service worker settle

    const title = await page.title();
    if (!/Ski Days/i.test(title)) problems.push(`unexpected title: ${title}`);
    const checks = await page.evaluate(() => ({
      official: typeof official !== 'undefined' && !!official && typeof official.hills === 'object',
      staleNote: typeof sourceLine === 'function'
        && sourceLine({ id: 'louise', official: { source_name: 'Test', updated: '2026-01-01', stale: true } }).includes('out of date')
        && !sourceLine({ id: 'louise', official: { source_name: 'Test', updated: '2026-01-01' } }).includes('out of date'),
      sw: 'serviceWorker' in navigator ? navigator.serviceWorker.getRegistration().then(r => !!r) : true,
    }));
    checks.sw = await checks.sw;
    if (!checks.official) problems.push('snow-report.json was not loaded into the page');
    if (!checks.staleNote) problems.push('stale hill note is not rendered by sourceLine()');
    if (!checks.sw) problems.push('service worker did not register');
  } finally {
    await browser.close();
    server.close();
  }
  if (problems.length) { console.error('Smoke test FAILED:\n  ' + problems.join('\n  ')); process.exit(1); }
  console.log('Smoke test ok: index.html loaded with no page or console errors');
})().catch(e => { console.error(e); server.close(); process.exit(1); });
