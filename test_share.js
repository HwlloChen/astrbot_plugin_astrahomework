/* App-owned lightbox regression tests; run with: node --test test_share.js
   The event-path harness tests wrapper behavior, not native browser scrolling. */
'use strict';
const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createHash } = require('node:crypto');
const assets = path.join(__dirname, 'webui/assets');
const script = fs.readFileSync(path.join(assets, 'share.js'), 'utf8');
const css = fs.readFileSync(path.join(assets, 'share.css'), 'utf8');
const touchTypes = ['touchstart', 'touchmove', 'touchend', 'touchcancel'];

class Node {
  constructor(className = '', parent = null) {
    this.className = className;
    this.parent = parent;
    this.listeners = [];
    this.attributes = {};
    this.isConnected = true;
    this.disabled = false;
    this.style = { setProperty() {}, removeProperty() {} };
    this.classList = { add() {}, remove() {} };
  }
  addEventListener(type, callback, options = {}) {
    const capture = typeof options === 'boolean' ? options : !!options.capture;
    if (!this.listeners.some((item) => item.type === type
        && item.callback === callback && item.capture === capture)) {
      this.listeners.push({ type, callback, capture, passive: !!options.passive });
    }
  }
  removeEventListener(type, callback, options = {}) {
    const capture = typeof options === 'boolean' ? options : !!options.capture;
    this.listeners = this.listeners.filter((item) => !(item.type === type
      && item.callback === callback && item.capture === capture));
  }
  closest(selector) {
    for (let node = this; node; node = node.parent) {
      if (node.className.split(' ').includes(selector.slice(1))) return node;
    }
    return null;
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes[name]; }
  appendChild(node) { node.parent = this; }
  getClientRects() { return [1]; }
  focus() { this.focused = true; }
}

// Capture runs from window to target; bubble runs from target to window.
function dispatch(target, type, extra = {}) {
  const route = [];
  for (let node = target; node; node = node.parent) route.push(node);
  const event = {
    type, target, defaultPrevented: false, stopped: false,
    preventDefault() { this.defaultPrevented = true; },
    stopPropagation() { this.stopped = true; },
    stopImmediatePropagation() { this.stopped = true; },
    ...extra
  };
  const invoke = (node, capture) => {
    for (const listener of node.listeners.filter((item) => item.type === type
        && item.capture === capture)) listener.callback(event);
  };
  for (const node of [...route].reverse()) {
    invoke(node, true);
    if (event.stopped) return event;
  }
  for (const node of route) {
    invoke(node, false);
    if (event.stopped) return event;
  }
  return event;
}

function harness({ vendor = true, count = 2 } = {}) {
  const window = new Node();
  window.matchMedia = () => ({ matches: true });
  const root = new Node();
  const shell = new Node();
  const handlers = {};
  let modal, active, options, index = 0;
  let upstreamCalls = 0;
  const makeSlide = (parent) => {
    const slide = new Node('gslide', parent);
    const media = new Node('gslide-media', slide);
    const image = new Node('', media);
    const description = new Node('gslide-description', slide);
    const inner = new Node('gdesc-inner', description);
    const title = new Node('gslide-title', inner);
    const text = new Node('gslide-desc', inner);
    const descendant = new Node('', text);
    slide.querySelector = () => inner;
    return { slide, media, image, description, inner, title, text, descendant };
  };
  const links = Array.from({ length: count }, () => {
    const link = new Node();
    link.href = '/image.png';
    link.querySelector = () => ({ alt: 'Image' });
    link.closest = () => ({ querySelector: () => ({ textContent: '<img onerror="bad">& text' }) });
    return link;
  });
  const document = {
    documentElement: root, activeElement: null,
    getElementById: (id) => id === 'page-shell' ? shell : null,
    querySelectorAll: () => links,
    querySelector: () => modal,
    createElement: () => {
      const node = new Node();
      Object.defineProperty(node, 'innerHTML', { get: () => node.textContent
        .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;') });
      return node;
    }
  };
  const gallery = {
    on: (name, callback) => { handlers[name] = callback; },
    getActiveSlide: () => active.slide,
    getActiveSlideIndex: () => index,
    openAt: (next) => {
      index = next;
      modal = new Node('glightbox-container', window);
      const slider = new Node('gslider', modal);
      active = makeSlide(slider);
      const close = new Node('gclose', modal);
      close.focus = () => { close.focused = true; document.activeElement = close; };
      const prev = new Node('gprev', modal);
      const nextButton = new Node('gnext', modal);
      modal.querySelector = (selector) => ({ '.gclose': close, '.gprev': prev, '.gnext': nextButton })[selector];
      modal.querySelectorAll = () => [close, prev, nextButton, active.inner];
      // Upstream emits open BEFORE registering its bubble-phase recognizer.
      handlers.open();
      touchTypes.forEach((type) => slider.addEventListener(type, (event) => {
        upstreamCalls++;
        event.preventDefault();
        active.media.transform = 'moved';
      }, false));
    }
  };
  if (vendor) window.GLightbox = (config) => { options = config; return gallery; };
  vm.runInNewContext(script, { window, document, GLightbox: window.GLightbox });
  return {
    window, shell, links, gallery, handlers, makeSlide,
    get modal() { return modal; }, get active() { return active; },
    get options() { return options; }, get upstreamCalls() { return upstreamCalls; },
    open: () => dispatch(links[0], 'click', { button: 0 }),
    close: () => handlers.close()
  };
}

test('lightbox opens without a homework text description', () => {
  const h = harness();
  h.open();
  assert.equal(h.options.elements[0].description, undefined);
  assert.equal(h.modal.listeners.filter((item) => item.type.startsWith('touch')).length, 0);
});

test('image touch phases still reach upstream swipe/pinch handlers', () => {
  const h = harness();
  h.open();
  for (const type of touchTypes) {
    const event = dispatch(h.active.image, type);
    assert.equal(event.stopped, false);
    assert.equal(event.defaultPrevented, true);
  }
  assert.equal(h.upstreamCalls, 4);
  assert.equal(h.options.touchNavigation, true);
  assert.equal(h.options.zoomable, true);
  assert.equal(h.options.draggable, true);
  assert.equal(h.options.keyboardNavigation, true);
});

test('delegation covers new slides, repeated load/change updates do not accumulate listeners', () => {
  const h = harness();
  h.open();
  const newSlide = h.makeSlide(h.active.slide.parent);
  for (let i = 0; i < 10; i++) {
    h.handlers.slide_after_load();
    h.handlers.slide_changed();
  }
  assert.equal(h.modal.listeners.length, 0);
  for (const type of touchTypes) {
    assert.equal(dispatch(newSlide.text, type).defaultPrevented, true);
  }
  assert.equal(h.upstreamCalls, 4);
});

test('close removes every touch/key listener; reopen installs exactly one set', () => {
  const h = harness();
  for (let i = 0; i < 3; i++) {
    h.open();
    const oldModal = h.modal;
    assert.equal(oldModal.listeners.length, 0);
    assert.equal(h.window.listeners.length, 1);
    assert.equal(h.shell.inert, true);
    h.close();
    assert.equal(oldModal.listeners.length, 0);
    assert.equal(h.window.listeners.length, 0);
    assert.equal(h.shell.inert, false);
    assert.equal(h.links[0].focused, true);
  }
});

test('keyboard trap stays separate from arrow/escape', () => {
  const h = harness();
  h.open();
  for (const key of ['ArrowRight', 'ArrowLeft', 'Escape']) {
    assert.equal(dispatch(h.modal, 'keydown', { key }).stopped, false);
  }
  const tab = dispatch(h.modal, 'keydown', { key: 'Tab', shiftKey: true });
  assert.equal(tab.defaultPrevented, true);
  assert.equal(tab.stopped, true);
  assert.equal(h.active.inner.focused, true);
});

test('no-library/no-image fallback and modified clicks retain ordinary links', () => {
  for (const config of [{ vendor: false }, { count: 0 }]) {
    const h = harness(config);
    assert.ok(h.links.every((link) => !link.listeners.length));
  }
  const h = harness();
  for (const extra of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }]) {
    assert.equal(dispatch(h.links[0], 'click', extra).defaultPrevented, false);
    assert.equal(h.modal, undefined);
  }
});

test('lightbox does not reserve or style a removed description area', () => {
  assert.doesNotMatch(css, /visibility:\s*hidden/);
  assert.match(css, /:root\.homework-viewer-open #page-shell \{ width: var\(--viewer-page-width\); \}/);
});

test('vendored GLightbox engine and CSS remain byte-for-byte upstream v3.3.1', () => {
  for (const [file, hash] of [
    ['glightbox.min.js', 'c67c59cdf980793b0216c9de9c6ebf688418838822af1e50b09439e3aa289ff3'],
    ['glightbox.min.css', '6d3f62d4d17969f9c70e9438cf671004725019e868123f2ebc295a006f8d5d2d']
  ]) {
    assert.equal(createHash('sha256').update(fs.readFileSync(path.join(assets, file))).digest('hex'), hash);
  }
});
