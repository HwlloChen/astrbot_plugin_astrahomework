/* Summary wrapper behavior plus the real vendored KaTeX security boundary. */
'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createHash } = require('node:crypto');
const assets = path.join(__dirname, 'webui/assets');
const katex = require(path.join(assets, 'katex.min.js'));
const script = fs.readFileSync(path.join(assets, 'share.js'), 'utf8');

function harness({ math = [], vendor = true, clipboard = true, reject = false } = {}) {
  const details = { open: false };
  const source = { textContent: '**summary** $x$', closest: () => details };
  const status = { textContent: '' };
  let click, copied;
  const copy = { hidden: true, addEventListener: (type, fn) => { click = fn; } };
  const calls = [];
  const nodes = math.map((text, index) => ({
    textContent: text,
    classList: { contains: (name) => name === 'block' && index > 0, add() {} }
  }));
  const document = {
    getElementById: (id) => ({ 'summary-content': { querySelectorAll: () => nodes },
      'summary-source': source, 'summary-status': status, 'copy-summary': copy })[id],
    querySelectorAll: () => [],
    querySelector: () => null
  };
  const window = { isSecureContext: clipboard, navigator: { clipboard: {
    writeText: async (text) => { if (reject) throw Error('Denied'); copied = text; }
  } } };
  if (vendor) window.katex = { render: (text, node, options) => {
    calls.push({ text, options });
    node.textContent = katex.renderToString(text, options);
  } };
  vm.runInNewContext(script, { window, document });
  return { nodes, calls, copy, source, status, details, click: () => click(), get copied() { return copied; } };
}

test('real KaTeX renders fractions and accessible MathML with constrained options', () => {
  const h = harness({ math: ['x^2', '\\frac{1}{2}'] });
  assert.match(h.nodes[1].textContent, /<math/);
  assert.match(h.nodes[1].textContent, /<mfrac>/);
  assert.equal(h.calls[0].options.trust, false);
  assert.equal(h.calls[0].options.maxExpand, 1000);
  assert.equal(h.calls[1].options.displayMode, true);
  assert.notEqual(h.calls[0].options.macros, h.calls[1].options.macros);
});

test('unsafe TeX cannot create links, images or HTML attributes', () => {
  for (const tex of ['\\href{javascript:alert(1)}{click}', '\\htmlClass{evil}{x}',
    '\\includegraphics{https://evil.example/a}']) {
    const h = harness({ math: [tex] });
    assert.doesNotMatch(h.nodes[0].textContent, /<(a|img)\b|class="evil"|href="javascript:/);
  }
});

test('invalid syntax and size limits preserve source with feedback', () => {
  for (const tex of ['\\invalidcommand', 'x'.repeat(10001)]) {
    const h = harness({ math: [tex] });
    assert.equal(h.nodes[0].textContent, tex);
    assert.match(h.status.textContent, /无法排版/);
  }
});

test('missing vendor preserves formulas and announces fallback', () => {
  const h = harness({ vendor: false, math: ['x^2'] });
  assert.equal(h.nodes[0].textContent, 'x^2');
  assert.match(h.status.textContent, /未能加载/);
});

test('clipboard copies source; denied writes open manual fallback and re-enable button', async () => {
  const h = harness();
  assert.equal(h.copy.hidden, false);
  await h.click();
  assert.equal(h.copied, h.source.textContent);
  assert.match(h.status.textContent, /已复制/);
  const denied = harness({ reject: true });
  await denied.click();
  assert.equal(denied.details.open, true);
  assert.equal(denied.copy.disabled, false);
  assert.match(denied.status.textContent, /复制失败/);
  assert.equal(harness({ clipboard: false }).copy.hidden, true);
});

test('official KaTeX JS/CSS hashes are pinned', () => {
  for (const [file, hash] of [
    ['katex.min.js', 'e8d885505949f3a5f4abdd5dd0d53696bd1371ad26ffbf4f310dcd77c8cdae89'],
    ['katex.min.css', '19095127357ed6d29fe0a63a6b000c913a89f7f1963b765dd3715e97c9852e75']
  ]) assert.equal(createHash('sha256').update(fs.readFileSync(path.join(assets, file))).digest('hex'), hash);
});
