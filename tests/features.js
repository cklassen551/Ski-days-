// Feature and security regression checks: booby-trapped shared trip links, two hills in one day,
// and nothing blocked by the content security policy. Outside requests (weather, avalanche, fonts) are blocked so the check is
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
    await page.addInitScript(() => {
      window.__csp = [];
      document.addEventListener('securitypolicyviolation', e => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI));
    });
    // A booby-trapped shared trip: hill name and website try to inject HTML and event handlers
    const evil = { v: 1, id: 'x1', name: 'Fun trip', hill: 'evilhill', start: '2026-12-20', end: '2026-12-21', items: { stay: [], eat: [], do: [] },
      hillInfo: { name: '<img src=x onerror="window.PWN=1">Evil', lat: 50, lon: -115, elev: 2000, region: 'rockies', area: 'AB',
        url: 'https://a.example/" onmouseover="window.PWN=2' } };
    const code = 'j' + Buffer.from(JSON.stringify(evil)).toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    await page.goto(base + 'index.html#trip=' + code, { waitUntil: 'load' });
    await page.waitForTimeout(1500);
    await page.click('#tiAdd');
    const r = await page.evaluate(() => {
      // log a day at the imported hill, with a second hill the same day, and render everything
      state.days.push({ id: 'z1', date: todayStr(), hill: 'evilhill', also: ['louise'], rating: 0, notes: '', buddies: [], track: null, cond: null });
      save(); render();
      ['report', 'stats', 'map', 'season'].forEach(v => showView(v));
      return {
        handlers: [...document.querySelectorAll('*')].some(el => [...el.attributes].some(a => /^on/i.test(a.name))),
        pwn: window.PWN || 0,
        url: (state.customHills.find(h => h.id === 'evilhill') || {}).url || '',
        ticket: (document.querySelector('#dayList .ticket .name') || {}).textContent || '',
        csp: window.__csp,
      };
    });
    if (r.handlers || r.pwn) problems.push('shared trip link injected HTML or event handlers');
    if (r.url) problems.push('unsafe hill website address was kept: ' + r.url);
    if (!/Evil.*\+ Lake Louise/.test(r.ticket)) problems.push('two-hill day not shown on the ticket: ' + r.ticket);
    if (r.csp.filter(v => !/^(img-src|style-src) .*x$/.test(v)).length) problems.push('content security policy blocked: ' + r.csp.join(', '));
  } finally {
    await browser.close();
    server.close();
  }
  if (problems.length) { console.error('Feature test FAILED:\n  ' + problems.join('\n  ')); process.exit(1); }
  console.log('Feature test ok');
})().catch(e => { console.error(e); server.close(); process.exit(1); });
