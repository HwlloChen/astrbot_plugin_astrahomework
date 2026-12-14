/* Real-browser regressions. See docs/en/webui.md for optional test setup. */
'use strict';
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');

(async () => {
  const server = spawn(process.env.ASTRA_TEST_PYTHON || 'python3', ['tests/browser_fixture.py'], {
    cwd: __dirname, stdio: ['ignore', 'pipe', 'inherit']
  });
  let browser;
  const startupTimer = setTimeout(() => server.kill(), 15000);
  try {
    const base = await new Promise((resolve, reject) => {
      server.stdout.once('data', (data) => resolve(data.toString().trim()));
      server.once('error', reject);
      server.once('exit', (code) => reject(new Error(`Fixture exited: ${code}`)));
    });
    clearTimeout(startupTimer);
    browser = await chromium.launch({ headless: true });
    const context = await browser.newContext();
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('console', (msg) => {
      if (msg.type() === 'error' && /Content Security Policy|Refused to|violates/i.test(msg.text())) errors.push(msg.text());
    });
    const out = process.env.ASTRA_SCREENSHOTS;
    if (out) fs.mkdirSync(out, { recursive: true });
    for (const width of [360, 390, 430, 768, 1024, 1440]) {
      for (const theme of ['light', 'dark']) {
        await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' });
        await page.setViewportSize({ width, height: 900 });
        for (const route of ['', '/whiteboard']) {
          const opened = !route && page.waitForResponse(response => response.url().endsWith('/full-key/opened'), {timeout: 5000});
          await page.goto(`${base}/share/full-key${route}`);
          if (opened) assert.equal((await opened).status(), 204);
          await page.evaluate(() => document.fonts.ready);
          if (route) await page.waitForFunction(() => document.querySelector('#board-stage').getAttribute('aria-busy') === 'false');
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `Overflow ${width} ${theme} ${route}`);
          if (out && [390, 1440].includes(width)) {
            await page.screenshot({ path: path.join(out, `${route ? 'whiteboard' : 'homework'}-${width}-${theme}.png`), fullPage: true });
          }
        }
      }
    }
    console.log('PASS: 24 layout/theme combinations without horizontal overflow or CSP errors');
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(`${base}/share/full-key/whiteboard#page-3`);
    await page.waitForFunction(() => document.querySelector('#board-page').value === '3' && document.querySelector('#board-stage').getAttribute('aria-busy') === 'false');
    assert.equal(await page.locator('#board-next').isDisabled(), true);
    assert.equal(await page.locator('#board-prev').isDisabled(), false);
    await page.locator('#board-prev').click();
    await page.waitForFunction(() => document.querySelector('#board-image').src.endsWith('/image/2') && document.querySelector('#board-stage').getAttribute('aria-busy') === 'false');
    assert.equal(await page.locator('#board-prev').isDisabled(), false);
    assert.equal(await page.locator('#board-page option').count(), 3);
    await page.locator('#board-prev').click();
    await page.waitForFunction(() => document.querySelector('#board-image').src.endsWith('/image/1') && document.querySelector('#board-stage').getAttribute('aria-busy') === 'false');
    assert.equal(await page.locator('#board-prev').isDisabled(), true);
    await page.locator('#board-in').click();
    assert.equal(await page.locator('#board-zoom').textContent(), '125%');
    const before = await page.locator('#board-image').getAttribute('style');
    const box = await page.locator('#board-stage').boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 - 80, box.y + box.height / 2);
    await page.mouse.up();
    assert.notEqual(await page.locator('#board-image').getAttribute('style'), before);
    assert.equal(await page.locator('#board-rotate, #board-fit').count(), 0);
    await page.locator('#board-stage').dblclick();
    await page.locator('#board-stage').focus();
    await page.keyboard.press('+');
    assert.equal(await page.locator('#board-zoom').textContent(), '125%');
    await page.keyboard.press('0');
    assert.equal(await page.locator('#board-zoom').textContent(), '100%');
    await page.locator('#board-fullscreen').click();
    await page.waitForFunction(() => !!document.fullscreenElement);
    await page.keyboard.press('Escape');
    await page.waitForFunction(() => !document.fullscreenElement);
    console.log('PASS: direct page links, all PDF pages including non-homework pages, bounds, zoom, pan, double-click reset, keyboard and fullscreen');

    // A failed image request must offer recovery and preserve its original link.
    await page.route('**/image/2', (route) => route.fulfill({ status: 503, body: 'unavailable' }));
    await page.locator('#board-next').click();
    await page.locator('#board-retry').waitFor({ state: 'visible' });
    assert.match(await page.locator('#board-message').textContent(), /未能加载/);
    assert.ok((await page.locator('#board-original').getAttribute('href')).endsWith('/image/2'));
    await page.unroute('**/image/2');
    await page.locator('#board-retry').click();
    await page.waitForFunction(() => document.querySelector('#board-message').hidden);
    assert.equal(await page.locator('#board-retry').isVisible(), false);

    await page.goto(`${base}/share/full-key`);
    await page.locator('a.homework-image').first().click();
    await page.locator('.glightbox-container').waitFor({ state: 'visible' });
    assert.equal(await page.locator('#page-shell').evaluate((node) => node.inert), true);
    await page.keyboard.press('Escape');
    await page.locator('.glightbox-container').waitFor({ state: 'detached' });
    assert.equal(await page.locator('a.homework-image').first().evaluate((node) => node === document.activeElement), true);
    assert.ok(await page.locator('.katex').count());
    await context.grantPermissions(['clipboard-write', 'clipboard-read']);
    await page.locator('#copy-summary').click();
    await page.waitForFunction(() => document.querySelector('#summary-status').textContent.includes('已复制'));
    assert.match(await page.evaluate(() => navigator.clipboard.readText()), /二次函数/);
    assert.equal((await page.locator('.brand').textContent()).replace(/\s+/g, ' ').trim(), 'A / H 今日白板作业');
    assert.equal(await page.locator('#theme-toggle, .command-caption, .rail-note').count(), 0);
    assert.equal(await page.locator('.powered-by a').count(), 2);
    assert.equal(await page.locator('.powered-by a').first().getAttribute('href'), 'https://github.com/HwlloChen/AstraHomework');
    // Preferences saved by older versions must not override the system.
    await page.evaluate(() => localStorage.setItem('astra-homework-theme', 'dark'));
    await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'reduce' });
    await page.reload();
    const paper = () => page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--ef-paper').trim());
    assert.equal(await paper(), '#f4f4f2');
    assert.equal(await page.locator('html').getAttribute('data-theme'), null);
    await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' });
    await page.waitForFunction(() => getComputedStyle(document.documentElement).getPropertyValue('--ef-paper').trim() === '#191919');
    await page.emulateMedia({ colorScheme: 'light', reducedMotion: 'no-preference' });
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    await page.waitForFunction(() => parseFloat(document.body.style.getPropertyValue('--contour-near-y')) < -1);
    const offsets = await page.evaluate(() => ({
      near: parseFloat(document.body.style.getPropertyValue('--contour-near-y')),
      far: parseFloat(document.body.style.getPropertyValue('--contour-far-y'))
    }));
    assert.ok(Math.abs(offsets.near) > Math.abs(offsets.far));
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.waitForFunction(() => getComputedStyle(document.body, '::before').transform === 'none'
      && document.body.style.getPropertyValue('--contour-near-y') === '');
    console.log('PASS: retry, lightbox focus, formulas, clipboard, system theme changes and scroll parallax/reduced motion');
    // A very long document must never scroll either background layer out of view.
    for (const viewport of [{ width: 390, height: 844 }, { width: 1440, height: 900 }]) {
      await page.setViewportSize(viewport);
      for (const colorScheme of ['light', 'dark']) {
        await page.emulateMedia({ colorScheme, reducedMotion: 'no-preference' });
        await page.goto(`${base}/share/full-key`);
        await page.evaluate(() => { document.querySelector('#summary-content').style.minHeight = '20000px'; });
        for (const position of [0, .5, 1]) {
          await page.evaluate((fraction) => window.scrollTo({
            top: (document.documentElement.scrollHeight - innerHeight) * fraction,
            behavior: 'instant'
          }), position);
          await page.waitForFunction((fraction) => {
            const distance = Math.min(180, innerHeight * .24);
            return Math.abs(parseFloat(document.body.style.getPropertyValue('--contour-near-y')) + distance * fraction) < 1;
          }, position);
          const layers = await page.evaluate(() => ['::before', '::after'].map((pseudo) => {
            const style = getComputedStyle(document.body, pseudo);
            const offset = style.transform === 'none' ? 0 : new DOMMatrixReadOnly(style.transform).m42;
            return {
              visible: style.display !== 'none',
              top: parseFloat(style.top) + offset,
              bottom: parseFloat(style.top) + parseFloat(style.height) + offset,
              repeat: style.maskRepeat,
              viewportHeight: innerHeight
            };
          }));
          for (const layer of layers.filter((layer) => layer.visible)) {
            assert.ok(layer.top <= 0 && layer.bottom >= layer.viewportHeight,
              `Background coverage ${viewport.width}/${colorScheme}/${position}: ${JSON.stringify(layer)}`);
            assert.equal(layer.repeat, 'repeat-y');
          }
        }
        if (out) {
          await page.evaluate(() => { document.getElementById('page-shell').style.visibility = 'hidden'; });
          await page.screenshot({ path: path.join(out, `contours-bottom-${viewport.width}-${colorScheme}.png`) });
          await page.evaluate(() => { document.getElementById('page-shell').style.visibility = ''; });
        }
      }
    }
    console.log('PASS: background covers 20,000px documents at top/middle/bottom, mobile/desktop, light/dark');


    const touchContext = await browser.newContext({
      viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true,
      reducedMotion: 'reduce'
    });
    const touchPage = await touchContext.newPage();
    await touchPage.goto(`${base}/share/full-key/whiteboard`);
    await touchPage.waitForFunction(() => document.querySelector('#board-stage').getAttribute('aria-busy') === 'false');
    await touchPage.locator('#board-stage').scrollIntoViewIfNeeded();
    const touchBox = await touchPage.locator('#board-stage').boundingBox();
    const cdp = await touchContext.newCDPSession(touchPage);
    const centerX = touchBox.x + touchBox.width / 2;
    const centerY = touchBox.y + touchBox.height / 2;
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [
      { x: centerX - 25, y: centerY, id: 1 }, { x: centerX + 25, y: centerY, id: 2 }
    ] });
    for (const distance of [35, 50, 70]) {
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [
        { x: centerX - distance, y: centerY, id: 1 }, { x: centerX + distance, y: centerY, id: 2 }
      ] });
    }
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    assert.ok(parseInt(await touchPage.locator('#board-zoom').textContent(), 10) > 100);
    // Reset before testing horizontal page swipes and vertical document scrolling.
    await touchPage.locator('#board-stage').focus();
    await touchPage.keyboard.press('0');
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [
      { x: centerX + 80, y: centerY, id: 1 }
    ] });
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [
      { x: centerX - 80, y: centerY, id: 1 }
    ] });
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await touchPage.waitForFunction(() => document.querySelector('#board-page').value === '2'
      && document.querySelector('#board-stage').getAttribute('aria-busy') === 'false');
    const scrollBefore = await touchPage.evaluate(() => window.scrollY);
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [
      { x: centerX, y: centerY, id: 1 }
    ] });
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [
      { x: centerX, y: centerY - 70, id: 1 }
    ] });
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    assert.ok(await touchPage.evaluate((before) => window.scrollY > before, scrollBefore));
    await touchPage.locator('#board-page').selectOption('1');
    await touchPage.waitForFunction(() => document.querySelector('#board-stage').getAttribute('aria-busy') === 'false');
    assert.equal(await touchPage.locator('.touch-help').evaluate((node) => getComputedStyle(node).display), 'inline');
    for (const button of await touchPage.locator('.board-toolbar button:visible').all()) {
      const size = await button.boundingBox();
      assert.ok(size.height >= 48 && size.width >= 44, `Touch target ${await button.getAttribute('id')}: ${size.width} × ${size.height}`);
    }
    for (const viewport of [{ width: 360, height: 780 }, { width: 844, height: 390 }]) {
      await touchPage.setViewportSize(viewport);
      assert.ok(await touchPage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    }
    if (out) {
      await touchPage.setViewportSize({ width: 390, height: 844 });
      await touchPage.locator('#board-stage').focus();
      await touchPage.keyboard.press('0');
      await touchPage.evaluate(() => {
        window.scrollTo(0, 0);
        return new Promise(requestAnimationFrame);
      });
      await touchPage.evaluate(() => document.activeElement?.blur());
      const size = await touchPage.evaluate(() => ({ width: window.innerWidth, height: document.documentElement.scrollHeight }));
      const capture = await cdp.send('Page.captureScreenshot', {
        format: 'png', captureBeyondViewport: true,
        clip: { x: 0, y: 0, ...size, scale: 1 }
      });
      fs.writeFileSync(path.join(out, 'whiteboard-touch-390.png'), Buffer.from(capture.data, 'base64'));
    }
    await touchContext.close();
    console.log('PASS: browser touch pinch, swipe pages, vertical scroll, touch target sizes, portrait and landscape');

    for (const key of ['summary-key', 'closed-key', 'unknown']) {
      const response = await page.goto(`${base}/share/${key}/whiteboard`);
      assert.equal(response.status(), 404);
    }
    await page.goto(`${base}/share/summary-key`);
    assert.equal(await page.locator('a[href$="/whiteboard"]').count(), 0);
    assert.equal(await page.locator('img').count(), 0);
    const noJS = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
    const fallback = await noJS.newPage();
    await fallback.goto(`${base}/share/full-key/whiteboard#page-3`);
    assert.equal(await fallback.locator('.board-page').count(), 3);
    assert.equal(await fallback.locator('#board-viewer').isVisible(), false);
    assert.equal(await fallback.locator('.board-page img').first().isVisible(), true);
    await fallback.goto(`${base}/share/full-key`);
    assert.equal(await fallback.locator('#summary-content h2').textContent(), '学习内容');
    await noJS.close();
    assert.deepEqual(errors, []);
    console.log('PASS: permission isolation and no-JavaScript fallbacks');
  } finally {
    clearTimeout(startupTimer);
    if (browser) await browser.close();
    server.kill();
    if (server.exitCode === null) await once(server, 'exit');
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
