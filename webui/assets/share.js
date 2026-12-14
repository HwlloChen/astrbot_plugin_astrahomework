/* Summary enhancement is independent from the optional image viewer. */
(() => {
  'use strict';
  const content = document.getElementById('summary-content');
  const source = document.getElementById('summary-source');
  const status = document.getElementById('summary-status');
  const copy = document.getElementById('copy-summary');
  if (!content || !source || !status || !copy) return;
  if (window.isSecureContext && window.navigator.clipboard) {
    copy.hidden = false;
    copy.addEventListener('click', async () => {
      copy.disabled = true;
      try {
        await window.navigator.clipboard.writeText(source.textContent);
        status.textContent = '已复制 Markdown 原文（含公式）。';
      } catch {
        source.closest('details').open = true;
        status.textContent = '复制失败，请在下方原文中长按或选择文字手动复制。';
      } finally {
        copy.disabled = false;
      }
    });
  }
  const formulas = content.querySelectorAll('.math');
  if (!formulas.length) return;
  if (!window.katex) {
    status.textContent = '公式排版资源未能加载，已保留 LaTeX 文本，可展开原文阅读。';
    return;
  }
  let failed = false;
  formulas.forEach((node) => {
    const tex = node.textContent.trim();
    try {
      // Never trust model-provided commands (URLs, HTML attributes, images).
      // Fresh macros per formula prevent global definitions crossing boundaries.
      if (tex.length > 10000) throw new Error('Formula exceeds rendering limit');
      window.katex.render(tex, node, {
        displayMode: node.classList.contains('block'),
        throwOnError: true, trust: false, strict: 'error',
        maxExpand: 1000, maxSize: 20, macros: {}, output: 'htmlAndMathml'
      });
    } catch {
      node.textContent = tex;
      node.classList.add('math-fallback');
      failed = true;
    }
  });
  if (failed) status.textContent = '部分公式无法排版，已保留 LaTeX 文本，可展开原文核对。';
})();

/* Highlight the current section in the sticky navigation. */
(() => {
  'use strict';
  const nav = document.querySelector('.section-nav');
  if (!nav || typeof window.IntersectionObserver !== 'function') return;
  const items = Array.from(nav.querySelectorAll('a'))
    .map((link) => ({ link, section: document.querySelector(link.getAttribute('href')) }))
    .filter((item) => item.section);
  if (!items.length) return;
  const setActive = (link) => items.forEach((item) => {
    if (item.link === link) item.link.setAttribute('aria-current', 'true');
    else item.link.removeAttribute('aria-current');
  });
  // Track the section occupying the upper part of the viewport.
  const observer = new IntersectionObserver((entries) => {
    const visible = entries.filter((entry) => entry.isIntersecting)
      .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
    if (!visible) return;
    const item = items.find((candidate) => candidate.section === visible.target);
    if (item) setActive(item.link);
  }, { rootMargin: '-15% 0px -70% 0px', threshold: 0 });
  items.forEach((item) => observer.observe(item.section));
})();

/* Progressive enhancement: without the upstream library links remain ordinary images. */
(() => {
  'use strict';
  const links = Array.from(document.querySelectorAll('a.homework-image'));
  if (!links.length || typeof window.GLightbox !== 'function') return;
  const shell = document.getElementById('page-shell');
  const root = document.documentElement;
  // v3.3.1 unconditionally injects a <style> if innerWidth - clientWidth > 0.
  // Lock scrolling before open so that measurement is zero, without changing
  // upstream or allowing inline style elements. Keep the page's gutter width.
  const lockScroll = () => {
    root.style.setProperty('--viewer-page-width', `${root.clientWidth}px`);
    root.classList.add('homework-viewer-open');
  };
  const unlockScroll = () => {
    root.classList.remove('homework-viewer-open');
    root.style.removeProperty('--viewer-page-width');
  };
  let opener = null;
  let modal = null;
  let status = null;
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const elements = links.map((link) => ({
    href: link.href,
    type: 'image',
    alt: link.querySelector('img').alt,
    zoomable: true,
    draggable: true
  }));
  // We bind links ourselves to preserve modified-click / no-JS navigation semantics.
  const gallery = GLightbox({
    elements,
    touchNavigation: true,
    keyboardNavigation: true,
    zoomable: true,
    draggable: true,
    loop: false,
    moreLength: 0,
    openEffect: reducedMotion ? 'none' : 'fade',
    closeEffect: reducedMotion ? 'none' : 'fade',
    slideEffect: reducedMotion ? 'none' : 'slide'
  });
  const controls = () => Array.from(modal.querySelectorAll('button:not(.disabled), [tabindex="0"]'))
    .filter((node) => {
      const slide = node.closest('.gslide');
      return node.getClientRects().length && !node.disabled
        && (!slide || slide === gallery.getActiveSlide());
    });
  const trap = (event) => {
    if (event.key !== 'Tab') return;
    const items = controls();
    if (!items.length) return;
    event.preventDefault();
    event.stopImmediatePropagation(); // replace upstream's forward-only Tab cycling
    const index = items.indexOf(document.activeElement);
    const next = (index + (event.shiftKey ? -1 : 1) + items.length) % items.length;
    items[next].focus();
  };
  const update = () => {
    if (!modal) return;
    status.textContent = `第 ${gallery.getActiveSlideIndex() + 1} / ${links.length} 张作业图片`;
  };
  gallery.on('open', () => {
    modal = document.querySelector('.glightbox-container');
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    modal.setAttribute('aria-label', '作业图片预览');
    modal.querySelector('.gclose').setAttribute('aria-label', '关闭预览 · Esc');
    modal.querySelector('.gprev').setAttribute('aria-label', '上一张作业图片');
    modal.querySelector('.gnext').setAttribute('aria-label', '下一张作业图片');
    status = document.createElement('div');
    status.className = 'viewer-status';
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    modal.appendChild(status);
    shell.inert = true;
    shell.setAttribute('aria-hidden', 'true');
    window.addEventListener('keydown', trap, true);
    update();
    modal.querySelector('.gclose').focus();
  });
  gallery.on('slide_changed', update);
  gallery.on('slide_after_load', update);
  gallery.on('close', () => {
    window.removeEventListener('keydown', trap, true);
    unlockScroll();
    shell.inert = false;
    shell.removeAttribute('aria-hidden');
    modal = status = null;
    if (opener && opener.isConnected) opener.focus();
  });
  links.forEach((link, index) => link.addEventListener('click', (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button) return;
    event.preventDefault();
    opener = link;
    lockScroll();
    try {
      gallery.openAt(index);
    } catch (error) {
      unlockScroll();
      throw error;
    }
  }));
})();

/* Move the two contour layers at different speeds while the reader scrolls. */
(() => {
  'use strict';
  const body = document.body;
  if (!body?.classList.contains('ef-contours') || !window.requestAnimationFrame) return;
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let frame = null;
  const draw = () => {
    frame = null;
    const height = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
    const progress = Math.max(0, Math.min(1, window.scrollY / height));
    const distance = Math.min(180, window.innerHeight * .24);
    body.style.setProperty('--contour-near-y', `${(-progress * distance).toFixed(2)}px`);
    body.style.setProperty('--contour-far-y', `${(-progress * distance * .45).toFixed(2)}px`);
  };
  const schedule = () => {
    if (!reducedMotion.matches && frame === null) frame = window.requestAnimationFrame(draw);
  };
  const syncMotion = () => {
    window.removeEventListener('scroll', schedule);
    if (frame !== null) window.cancelAnimationFrame(frame);
    frame = null;
    if (reducedMotion.matches) {
      body.style.removeProperty('--contour-near-y');
      body.style.removeProperty('--contour-far-y');
    } else {
      window.addEventListener('scroll', schedule, { passive: true });
      schedule();
    }
  };
  window.addEventListener('resize', schedule, { passive: true });
  window.addEventListener('pageshow', schedule);
  if (typeof window.ResizeObserver === 'function') new window.ResizeObserver(schedule).observe(body);
  reducedMotion.addEventListener?.('change', syncMotion);
  syncMotion();
})();

if (document.body?.dataset?.open) {
  window.addEventListener('load', () => {
    const report = () => {
      if (document.visibilityState !== 'visible') return;
      document.removeEventListener('visibilitychange', report);
      fetch(location.pathname + '/opened', {
        method: 'POST', headers: { 'X-Page-Open': document.body.dataset.open },
        credentials: 'omit', keepalive: true
      }).catch(() => {});
    };
    document.addEventListener('visibilitychange', report);
    report();
  }, { once: true });
}
