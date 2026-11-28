// Isolated headless Chrome smoke tests. No real API, database, or accounts.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises';
import { createServer } from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

const chrome = [process.env.CHROME_BIN, 'C:/Program Files/Google/Chrome/Application/chrome.exe', '/usr/bin/chromium', '/usr/bin/google-chrome'].find(p => p && existsSync(p));
const index = await readFile(new URL('./static/index.html', import.meta.url), 'utf8');
const browserFixture = String.raw`<script>
const get = s => document.querySelector(s);
const calls = [];
const admin = {id: 1, full_name: 'Admin Uji', username: 'uji', role: 'admin'};
sessionStorage.setItem('srs_store_session', JSON.stringify({token: 'fixture-access', refreshToken: 'fixture-refresh', user: admin}));
const order = {id: 2, order_number: 'XFER-02', username: 'pembeli', recipient_name: 'Penerima', phone: 'PRIVATE-PHONE', items: [], subtotal: 25000, created_at: '2026-10-02T06:00:00Z', status: 'under_review', payment_method: 'bank_transfer', has_proof: true};
let failProducts = true;
window.fetch = async (url, options) => {
  const {pathname: p, searchParams: q} = new URL(url, location.href);
  calls.push([p, q.get('days'), options.method]);
  const json = (value, status = 200) => new Response(JSON.stringify(value), {status, headers: {'content-type': 'application/json'}});
  if (p === '/api/auth/me') return json(admin);
  if (p === '/api/health') return json({});
  if (p === '/api/categories') return json([]);
  if (p === '/api/products' || p === '/api/admin/users') return json({items: []});
  if (p === '/api/admin/dashboard') return json({from: '2026-10-01', to: '2026-10-02', time_zone: 'UTC', currency: 'IDR', pending_reviews: 1, totals: {revenue: 25000, paid_orders: 1, orders: 2}, series: [{date: '2026-10-01', revenue: 0, paid_orders: 0}, {date: '2026-10-02', revenue: 25000, paid_orders: 1}]});
  if (p === '/api/admin/orders') return json({items: [order, {...order, id: 3, order_number: 'COD-03', payment_method: 'cod', has_proof: false}]});
  if (p === '/api/orders/2/proof') return new Response(new Blob(['fixture'], {type: 'image/png'}));
  if (p === '/api/admin/products' && options.method === 'POST') return json({message: 'Produk tersimpan.'});
  if (p === '/api/admin/products') return failProducts ? json({detail: 'Katalog tidak tersedia'}, 503) : json({items: []});
  throw Error('Unexpected request ' + p);
};
const expect = (value, message) => { if (!value) throw Error(message); };
const until = async (callback, message) => {
  for (let i = 0; i < 90; i++) {
    if (callback()) return;
    await new Promise(resolve => setTimeout(resolve, 15));
  }
  throw Error(message);
};
addEventListener('load', async () => {
  try {
    await until(() => get('[data-view="admin"]:not(.hidden)'), 'Admin access missing');
    get('[data-view="admin"]').click();
    await until(() => get('#adminStats').textContent.includes('25.000'), 'Summary not rendered');
    get('[data-chart-day="0"]').focus();
    await until(() => get('#adminChartReadout').textContent.includes('1 Okt'), 'Chart keyboard focus missing');
    get('#adminRange').value = '7';
    get('#adminRange').dispatchEvent(new Event('change'));
    await until(() => calls.some(([p, days]) => p.endsWith('/dashboard') && days === '7'), 'Range not applied');
    (await until(() => !get('[data-admin-queue]').disabled, 'Queue did not finish loading'));
    get('[data-admin-queue]').click();
    await until(() => get('[data-view-proof="2"]'), 'Legacy proof action missing');
    expect(!get('[data-view-proof="3"], [data-decision][data-order="3"]'), 'Unusable proof actions exposed');
    expect(!get('#adminOrders').textContent.includes('PRIVATE-PHONE'), 'Phone exposed in order listing');
    get('[data-view-proof="2"]').click();
    await until(() => get('#adminProofDialog[open]'), 'Proof did not open in the page');
    get('#adminProofDialog button').click();
    await until(() => !get('#adminProofDialog[open]'), 'Proof dialog did not close');
    get('#adminOrderSearch').value = 'nothing-matched';
    get('#adminOrderSearch').dispatchEvent(new Event('input'));
    expect(get('#adminOrders').textContent.includes('Tidak ada hasil'), 'Order search empty state missing');
    get('[data-admin-tab="products"]').click();
    await until(() => get('#adminProducts').textContent.includes('Katalog tidak tersedia'), 'Product load error missing');
    failProducts = false;
    get('#adminProducts [data-admin-retry]').click();
    await until(() => get('#adminProducts').textContent.includes('Belum ada produk'), 'Retry did not clear error');
    get('#productForm').dispatchEvent(new Event('submit', {cancelable: true}));
    await until(() => get('#productNotice').textContent.includes('Produk tersimpan.'), 'Product success notice erased');
    get('[data-admin-tab="reports"]').click();
    get('#reportFrom').value = '2026-11-15';
    get('#reportTo').value = '2026-11-14';
    get('[data-report-format="xlsx"]').click();
    expect(get('#reportNotice').textContent.includes('sebelum'), 'Inverted report range not explained');
    expect(!calls.some(([p]) => p.endsWith('/reports')), 'Invalid report range reached API');
    expect(get('#adminView').scrollWidth <= innerWidth, 'Workspace overflows viewport');
    document.documentElement.dataset.adminTest = 'PASS';
  } catch (error) { document.documentElement.dataset.adminTest = error.message; }
});
</script>`;

for (const width of [1280, 500]) {
  test(`admin workspace at ${width}px`, {skip: !chrome && 'Chrome not found'}, async () => {
    const temp = process.env.TMPDIR || os.tmpdir();
    await mkdir(temp, {recursive: true});
    const profile = await mkdtemp(path.join(temp, 'admin-ui-'));
    const server = createServer(async (req, res) => {
      if (['/static/admin-workspace.css', '/static/storefront.css'].includes(req.url)) {
        const css = await readFile(new URL(`.${req.url}`, import.meta.url), 'utf8');
        return res.writeHead(200, {'content-type': 'text/css'}).end(css);
      }
      if (req.url !== '/') return res.writeHead(404).end();
      res.writeHead(200, {'content-type': 'text/html; charset=utf-8', 'content-security-policy': "default-src 'self' 'unsafe-inline' data: blob:"});
      res.end(index.replace('</head>', browserFixture + '</head>'));
    });
    try {
      await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
      const args = ['--headless', '--disable-gpu', '--no-sandbox', '--disable-background-networking', '--no-first-run', '--disable-extensions', '--virtual-time-budget=3500', `--window-size=${width},900`, `--user-data-dir=${profile}`, '--dump-dom', `http://127.0.0.1:${server.address().port}/`];
      const dom = await new Promise((resolve, reject) => {
        const child = spawn(chrome, args, {timeout: 20000});
        let output = '', errors = '';
        child.stdout.setEncoding('utf8').on('data', part => { output += part; });
        child.stderr.setEncoding('utf8').on('data', part => { errors += part; });
        child.on('error', reject);
        child.on('close', code => code === 0 ? resolve(output) : reject(Error(errors)));
      });
      assert.equal(dom.match(/data-admin-test="([^"]*)"/)?.[1], 'PASS');
    } finally {
      server.close();
      await rm(profile, {recursive: true, force: true, maxRetries: 8, retryDelay: 100});
    }
  });
}
