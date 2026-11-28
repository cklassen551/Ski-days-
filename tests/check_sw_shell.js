// Fails if any file listed in sw.js's SHELL array is missing (the service worker install would fail).
// Run: node tests/check_sw_shell.js
const fs = require('fs'), path = require('path');
const root = path.resolve(__dirname, '..');
const src = fs.readFileSync(path.join(root, 'sw.js'), 'utf8');
const m = src.match(/const SHELL\s*=\s*(\[[^\]]*\])/);
if (!m) { console.error('Could not find the SHELL list in sw.js'); process.exit(1); }
const shell = JSON.parse(m[1].replace(/'/g, '"'));
const missing = shell.filter(f => f !== './' && !fs.existsSync(path.join(root, f)));
if (missing.length) { console.error('Missing files in sw.js SHELL:', missing.join(', ')); process.exit(1); }
console.log(`sw.js SHELL ok (${shell.length} entries)`);
