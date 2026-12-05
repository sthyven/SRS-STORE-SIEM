// Run with node --test store/test_buyer_ui.mjs; set CHROME_BIN if needed.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { createServer } from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

const chrome = [process.env.CHROME_BIN, 'C:/Program Files/Google/Chrome/Application/chrome.exe', '/usr/bin/chromium', '/usr/bin/google-chrome'].find(x => x && existsSync(x));
const html = await readFile(new URL('./static/index.html', import.meta.url), 'utf8');

async function runBrowser(demo, scenario, width = 1100, role = 'customer') {
  const profile = await mkdtemp(path.join(process.env.TMPDIR || os.tmpdir(), 'buyer-ui-'));
  const fixture = `<script>
    const get = selector => document.querySelector(selector);
    const check = (ok, message) => { if (!ok) throw new Error(message); };
    const until = async predicate => {
      for (let i = 0; i < 400; i++) {
        const value = predicate();
        if (value) return value;
        await new Promise(resolve => setTimeout(resolve, 10));
      }
      throw new Error('Timed out waiting for UI');
    };
    const buyer = {id: 7, role: ${JSON.stringify(role)}, full_name: 'Pembeli Uji', username: 'uji', email: 'uji@example.invalid'};
    sessionStorage.setItem('srs_store_session', JSON.stringify({token: 'fixture-access', refreshToken: 'fixture-refresh', user: buyer}));
    const calls = [];
    let checkoutFails = true;
    let cartFails = false;
    let logoutFails = false;
    let refreshResponse;
    let checkoutRelease;
    let loginRelease;
    let paid = false;
    let emptyCart = false;
    let avatar = null;
    let providers = {google: true, smtp: false};
    let avatarType = null;
    let featuredProducts = [];
    const carouselTimers = new Map();
    const originalInterval = window.setInterval;
    window.setInterval = (callback, delay, ...args) => {
      if (delay === 5000 || delay === 20000) carouselTimers.set(delay, callback);
      return originalInterval(callback, delay, ...args);
    };
    window.confirm = () => true;
    window.fetch = async (url, options = {}) => {
      const pathname = new URL(url, location.href).pathname;
      calls.push([pathname, options]);
      const order = {id: 41, order_number: 'TEST-41', payment_method: 'qris', payment_is_demo: true, status: paid ? 'approved' : 'awaiting_payment', payment_status: paid ? 'paid' : 'pending', items: [], created_at: '2026-01-01'};
      const json = (body, status = 200) => new Response(JSON.stringify(body), {status, headers: {'content-type': 'application/json'}});
      if (pathname === '/api/health') return json({demo_payments: ${demo}});
      if (pathname === '/api/auth/me') return json(buyer);
      if (pathname === '/api/auth/providers') return json(providers);
      if (pathname === '/api/auth/me/avatar') {
        if (options.method === 'PUT') { avatar = options.body; avatarType = avatar.type; return json({message: 'Foto profil disimpan.'}); }
        if (options.method === 'DELETE') { avatar = null; return json({message: 'Foto profil dihapus.'}); }
        return avatar ? new Response(avatar) : json({detail: 'Belum ada foto profil.'}, 404);
      }
      if (pathname === '/api/auth/logout') return json({}, logoutFails ? 503 : 200);
      if (pathname === '/api/auth/login') {
        await new Promise(resolve => { loginRelease = resolve; });
        return json({detail: 'Data masuk tidak cocok'}, 401);
      }
      if (pathname === '/api/auth/refresh') return new Promise(resolve => { refreshResponse = () => resolve(json({access_token: 'stale-renewal'})); });
      if (pathname === '/api/cart') return cartFails ? json({detail: 'Gagal memuat tas'}, 503) : json({items: emptyCart ? [] : [{product_id: 8, name: 'Buku', price: 30000, stock: 4, quantity: 1, line_total: 30000}]});
      if (pathname === '/api/products') return json({items: new URL(url, location.href).searchParams.has('search') ? [] : featuredProducts});
      if (pathname === '/api/categories') return json([]);
      if (pathname === '/api/work/orders') return json({items: []});
      if (pathname === '/api/checkout') {
        await new Promise(resolve => { checkoutRelease = resolve; });
        if (checkoutFails) return json({detail: 'Stok berubah'}, 409);
        cartFails = true;
        return json(order);
      }
      if (pathname === '/api/orders') return json({items: [order, {...order, id: 42, payment_method: 'bank_transfer', payment_is_demo: false, status: 'awaiting_proof'}, {...order, id: 43, payment_is_demo: false, status: 'awaiting_payment'}]});
      if (pathname === '/api/orders/41/pay') { paid = true; return json({...order, payment_status: 'paid'}); }
      if (/^\\/api\\/orders\\/\\d+\\/messages$/.test(pathname)) return json({items: []});
      if (pathname === '/expired') return json({}, 401);
      throw new Error('Unexpected request: ' + pathname);
    };
    window.addEventListener('load', async () => {
      try {
        await until(() => buyer.role === 'customer' ? get('#cartCount').textContent === '1' : get('#accountButton').textContent === 'Pembeli');
        await (${scenario.toString()})();
        document.documentElement.dataset.uiTest = 'PASS';
      } catch (error) { document.documentElement.dataset.uiTest = error.message; }
    });
  </script>`;
  const server = createServer(async (req, res) => {
    if (req.url === '/static/storefront.css') {
      const css = await readFile(new URL('./static/storefront.css', import.meta.url), 'utf8');
      return res.writeHead(200, {'Content-Type': 'text/css'}).end(css);
    }
    if (req.url !== '/') { res.writeHead(404).end(); return; }
    res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': "default-src 'self' 'unsafe-inline' data: blob:"});
    res.end(html.replace('</head>', `${fixture}</head>`));
  });
  try {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    const args = ['--headless', '--disable-gpu', '--no-sandbox', '--disable-background-networking', '--no-first-run', '--disable-extensions', '--virtual-time-budget=8000', `--window-size=${width},900`, `--user-data-dir=${profile}`, '--dump-dom', `http://127.0.0.1:${server.address().port}/`];
    const dom = await new Promise((resolve, reject) => {
      const child = spawn(chrome, args, {timeout: 20000});
      let output = '', errors = '';
      child.stdout.setEncoding('utf8').on('data', chunk => { output += chunk; });
      child.stderr.setEncoding('utf8').on('data', chunk => { errors += chunk; });
      child.on('error', reject);
      child.on('close', code => code === 0 ? resolve(output) : reject(new Error(errors)));
    });
    assert.equal(dom.match(/data-ui-test="([^"]+)"/)?.[1], 'PASS', 'page never reported a result (load did not finish)');
  } finally {
    server.close();
    await rm(profile, {recursive: true, force: true, maxRetries: 10, retryDelay: 100});
  }
}

test('clicking Keluar revokes the session with the refresh bearer and clears it locally', {skip: !chrome}, () => runBrowser(false, async () => {
  get('#accountButton').click();
  const logout = get('[data-profile-logout]');
  check(logout, 'Profile logout button missing');
  logout.click();
  const call = await until(() => calls.find(([name]) => name === '/api/auth/logout')).catch(() => { throw new Error('Clicking Keluar did not call logout'); });
  check(call[1].headers.Authorization === 'Bearer fixture-refresh', 'Logout did not send the refresh bearer');
  await until(() => get('#accountButton').textContent === 'Masuk');
  check(!sessionStorage.getItem('srs_store_session'), 'Logout did not clear local session');
  check(!get('[data-overlay="profile"]'), 'Logout did not close profile');
  const expired = api('/expired').catch(() => {});
  await expired;
  check(!refreshResponse, 'Anonymous request attempted a token refresh');
}));

test('profile has no duplicate orders action and a refresh cannot resurrect logout', {skip: !chrome}, () => runBrowser(false, async () => {
  get('#accountButton').click();
  check(!get('[data-overlay="profile"] button[data-profile-orders]'), 'Profile contains a duplicate orders action');
  const expired = api('/expired').catch(() => {});
  await until(() => refreshResponse);
  logoutFails = true;
  get('[data-profile-logout]').click();
  await until(() => get('#accountButton').textContent === 'Masuk');
  check(get('.toast.error'), 'Failed revocation was not reported');
  refreshResponse();
  await expired;
  check(!sessionStorage.getItem('srs_store_session') && !state.token, 'Stale refresh restored the session');
}));

test('live checkout only offers COD and customer orders have no proof upload', {skip: !chrome}, () => runBrowser(false, async () => {
  get('#cartButton').click();
  (await until(() => get('[data-start-checkout]'))).click();
  for (const method of ['qris', 'card', 'retail']) {
    const radio = get(`input[value="${method}"]`);
    check(radio?.disabled, method + ' should be visible but unavailable');
    check(radio.closest('label').querySelector('svg'), method + ' has no logo');
    check(radio.closest('label').textContent.includes('Belum tersedia'), method + ' has no unavailable message');
  }
  check(get('input[value="cod"]').checked, 'Available method is not selected');
  check(getComputedStyle(get('.checkout-layout')).gridTemplateColumns.split(' ').length === 1, 'Narrow checkout should stack sections');
  get('[data-view="orders"]').click();
  await until(() => get('#ordersList').textContent.includes('TEST-41'));
  check(!get('#ordersList input[type="file"]'), 'Legacy order still allows buyers to upload proof');
  check(!get('[data-pay-order]'), 'Live order offers simulated payment');
}, 500));

test('demo checkout submits once, keeps errors inline, and supports payment from orders', {skip: !chrome}, () => runBrowser(true, async () => {
  get('#cartButton').click();
  (await until(() => get('[data-start-checkout]'))).click();
  const qris = get('input[value="qris"]');
  check(qris && !qris.disabled, 'QRIS should be selectable in demo');
  check(get('#checkoutForm').textContent.includes('uang nyata'), 'Demo disclaimer missing');
  qris.click();
  get('[name="phone"]').value = '08123456789';
  get('[name="address"]').value = 'Jalan Pengujian Nomor 10';
  const form = get('#checkoutForm');
  form.requestSubmit();
  form.requestSubmit();
  await until(() => checkoutRelease);
  check(calls.filter(([name]) => name === '/api/checkout').length === 1, 'Double submit created multiple checkout requests');
  checkoutRelease();
  await until(() => get('#checkoutNotice').textContent.includes('Stok berubah'));
  check(get('[name="address"]').value === 'Jalan Pengujian Nomor 10', 'Checkout lost the buyer address');
  checkoutRelease = null;
  checkoutFails = false;
  form.requestSubmit();
  await until(() => checkoutRelease);
  const sent = calls.filter(([name]) => name === '/api/checkout').at(-1)[1];
  check(JSON.parse(sent.body).payment_method === 'qris', 'Checkout sent the wrong method');
  checkoutRelease();
  const pay = await until(() => get('[data-pay-order="41"]'));
  check(!get('[data-pay-order="43"]'), 'A non-demo order offers simulated payment');
  check(get('#ordersView').classList.contains('active'), 'Cart refresh failure prevented order navigation');
  check(!get('#checkoutForm'), 'Successful checkout stayed open');
  pay.click();
  await until(() => paid && !get('[data-pay-order="41"]'));
  check(get('#ordersList').textContent.includes('Lunas'), 'Payment success did not update order');
}));

test('login sends one request and preserves errors in the open form', {skip: !chrome}, () => runBrowser(false, async () => {
  get('#accountButton').click();
  get('[data-profile-logout]').click();
  get('#accountButton').click();
  const form = get('#authForm');
  form.elements.username.value = 'uji';
  form.elements.password.value = 'fixture-only';
  form.requestSubmit();
  form.requestSubmit();
  await until(() => loginRelease);
  check(calls.filter(([name]) => name === '/api/auth/login').length === 1, 'Double submit sent multiple login requests');
  loginRelease();
  await until(() => get('#authNotice').textContent.includes('Data masuk tidak cocok'));
  check(!form.querySelector('[type="submit"]').disabled, 'Login did not allow retry');
}));

test('auth modal offers Google, explains missing email delivery and animates the brand panel', {skip: !chrome}, () => runBrowser(false, async () => {
  get('#accountButton').click();
  get('[data-profile-logout]').click();
  await until(() => get('#accountButton').textContent === 'Masuk');
  get('#accountButton').click();
  await until(() => get('#googleAuth') && !get('#googleAuth').hidden);
  check(get('#googleAuth').getAttribute('href') === '/api/auth/google/start', 'Google button does not start the server flow');
  get('[data-auth-mode="register"]').click();
  await until(() => get('#sendEmailCode'));
  check(get('#sendEmailCode').disabled, 'Email code button enabled without SMTP configuration');
  check(get('#otpAvailability').textContent.includes('belum aktif'), 'Missing email delivery is not explained');
  check(get('.auth-brand img') && get('.auth-brand').textContent.includes('UMBRELLA STORE'), 'Auth brand panel missing');
  providers = {google: false, smtp: true};
  get('[data-close-modal]').click();
  get('#accountButton').click();
  await until(() => get('#googleAuth'));
  await new Promise(resolve => setTimeout(resolve, 60));
  check(get('#googleAuth').getAttribute('aria-disabled') === 'true', 'Unconfigured Google login is not marked unavailable');
  check(!get('#googleAuth').hasAttribute('href'), 'Unconfigured Google button still navigates');
  check(get('.brand-mark img'), 'Brand emblem missing');
}));

test('radial navigation fans out and reaches cart, catalogue and account', {skip: !chrome}, () => runBrowser(false, async () => {
  const nav = get('#radialNav');
  const hub = get('#radialHub');
  check(nav && getComputedStyle(nav).display !== 'none', 'Radial navigation hidden on mobile');
  check(hub.getAttribute('aria-expanded') === 'false', 'Hub should start collapsed');
  hub.click();
  await until(() => hub.getAttribute('aria-expanded') === 'true', 'Hub did not open');
  const cart = get('.radial-items [data-lens-cart]');
  check(cart.getClientRects().length, 'Radial items are not laid out');
  const dx = parseFloat(cart.style.getPropertyValue('--x'));
  const dy = parseFloat(cart.style.getPropertyValue('--y'));
  check(Number.isFinite(dx) && Number.isFinite(dy) && Math.hypot(dx, dy) > 80, 'Arc radius not applied');
  cart.click();
  await until(() => hub.getAttribute('aria-expanded') === 'false', 'Selecting an item should close the arc');
  await until(() => get('[data-overlay="cart"]'), 'Cart did not open from the dock');
  get('[data-close-modal]').click();
  await until(() => !get('[data-overlay="cart"]'), 'Cart did not close');
  get('[data-lens-account]').click();
  await until(() => get('[data-overlay="profile"]'), 'Account did not open from the dock');
  get('[data-close-modal]').click();
  await until(() => !get('[data-overlay="profile"]'), 'Profile did not close');
  get('[data-lens-catalog]').click();
  await until(() => get('#homeView').classList.contains('active'), 'Catalogue view not active');
  await until(() => document.activeElement === get('#catalogTitle'), 'Catalogue did not take focus');
}, 500));

test('profile accepts a photo and restores initials after removal', {skip: !chrome}, () => runBrowser(false, async () => {
  get('#accountButton').click();
  await until(() => !get('#avatarForm button[type=submit]')?.disabled);
  const canvas = document.createElement('canvas');
  const blob = await new Promise(resolve => canvas.toBlob(resolve));
  const files = new DataTransfer();
  files.items.add(new File([blob], 'profile.png', {type: 'image/png'}));
  get('#avatarFile').files = files.files;
  get('#avatarForm').requestSubmit();
  await until(() => get('#profilePhoto').naturalWidth && get('#avatarNotice').textContent.includes('disimpan'));
  check(avatarType === 'image/png' && get('#profileInitial').hidden, 'Profile photo not shown');
  get('#removeAvatar').click();
  await until(() => get('#avatarNotice').textContent.includes('dihapus'));
  check(get('#profilePhoto').hidden && !get('#profileInitial').hidden, 'Initials not restored');
  check(!get('.hero-orbit'), 'Decorative circles remain');
}));

test('hero rotates and picks up new products independently of catalogue search', {skip: !chrome}, () => runBrowser(false, async () => {
  const product = (id, name) => ({id, name, image_url: '/static/placeholder.svg', price: 1000, stock: 2});
  const featured = () => get('#heroName')?.textContent;
  featuredProducts = [product(2, 'Kursi'), product(1, 'Meja')];
  await until(() => carouselTimers.has(20000));
  await carouselTimers.get(20000)();
  check(featured() === 'Kursi', 'Newest product not shown');
  carouselTimers.get(5000)();
  check(featured() === 'Meja', 'Autoplay did not advance');
  get('#heroToggle').click();
  carouselTimers.get(5000)();
  check(featured() === 'Meja', 'Pause ignored');
  get('#heroNext').click();
  check(featured() === 'Kursi', 'Manual wrapping navigation failed');
  const search = get('#searchInput');
  search.value = 'tidak-ada';
  search.dispatchEvent(new Event('input'));
  featuredProducts = [product(3, 'Lampu baru'), ...featuredProducts];
  await carouselTimers.get(20000)();
  check(featured() === 'Lampu baru', 'Newly published product did not enter the carousel');
}));

test('courier can reach the work queue from mobile navigation', {skip: !chrome}, () => runBrowser(false, async () => {
  get('#radialHub').click();
  await until(() => get('#radialHub').getAttribute('aria-expanded') === 'true', 'Radial menu did not open');
  const workLink = get('.radial-nav .courier-only[data-view="work"]');
  check(workLink.getClientRects().length, 'Courier navigation is not visible on mobile');
  workLink.click();
  await until(() => get('#workList').textContent.includes('Belum ada pesanan'));
  check(workLink.getAttribute('aria-current') === 'page', 'Work view is not marked current');
}, 500, 'courier'));

test('empty cart offers a route to the catalogue and Escape restores focus', {skip: !chrome}, () => runBrowser(false, async () => {
  emptyCart = true;
  const cart = get('#cartButton');
  cart.focus();
  cart.click();
  await until(() => get('[data-browse-catalog]')).catch(() => { throw new Error('Empty cart has no catalogue action'); });
  check(get('[data-overlay="cart"]').contains(document.activeElement), 'Cart did not take keyboard focus');
  document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));
  check(document.activeElement === cart, 'Escape did not restore cart trigger focus');
  cart.click();
  (await until(() => get('[data-browse-catalog]'))).click();
  check(document.activeElement === get('#catalogTitle'), 'Keep shopping did not focus the catalogue');
}));

test('boot splash clears itself and Escape closes the radial menu', {skip: !chrome}, () => runBrowser(false, async () => {
  await until(() => !get('#boot') || get('#boot').classList.contains('gone'), 'Boot splash never dismissed');
  const hub = get('#radialHub');
  hub.click();
  await until(() => hub.getAttribute('aria-expanded') === 'true', 'Radial menu did not open');
  document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));
  await until(() => hub.getAttribute('aria-expanded') === 'false', 'Escape did not close the radial menu');
  check(document.activeElement === hub, 'Focus not returned to the hub');
}));
