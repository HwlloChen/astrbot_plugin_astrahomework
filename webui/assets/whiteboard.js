/* The original figures stay usable if this enhancement cannot initialize. */
(() => {
  'use strict';
  const viewer = document.getElementById('board-viewer');
  const pages = document.getElementById('board-pages');
  if (!viewer || !pages) return;
  const stage = document.getElementById('board-stage');
  const image = document.getElementById('board-image');
  const select = document.getElementById('board-page');
  const message = document.getElementById('board-message');
  const status = document.getElementById('board-status');
  const description = document.getElementById('board-description');
  const original = document.getElementById('board-original');
  const zoomOutput = document.getElementById('board-zoom');
  const previous = document.getElementById('board-prev');
  const next = document.getElementById('board-next');
  const zoomIn = document.getElementById('board-in');
  const zoomOut = document.getElementById('board-out');
  const retry = document.getElementById('board-retry');
  const fullscreen = document.getElementById('board-fullscreen');
  const records = Array.from(pages.querySelectorAll('.board-page')).map((figure) => ({
    id: figure.id,
    link: figure.querySelector('a'),
    alt: figure.querySelector('img').alt,
    text: figure.querySelector('.homework-text').textContent
  }));
  if (!records.length) return;
  let index = 0;
  let zoom = 1;
  let base = 1;
  let panX = 0;
  let panY = 0;
  let ready = false;
  let timer;
  let gesture = null;
  const pointers = new Map();
  let swipe = null;

  // Keep some image visible at all times, including after zoom or resize.
  const render = () => {
    if (!ready) return;
    const width = image.naturalWidth * base * zoom;
    const height = image.naturalHeight * base * zoom;
    const limitX = Math.max(0, (width - stage.clientWidth) / 2);
    const limitY = Math.max(0, (height - stage.clientHeight) / 2);
    panX = Math.max(-limitX, Math.min(limitX, panX));
    panY = Math.max(-limitY, Math.min(limitY, panY));
    image.style.width = `${image.naturalWidth * base}px`;
    image.style.height = `${image.naturalHeight * base}px`;
    image.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
    stage.classList.toggle('is-zoomed', zoom > 1);
    zoomOutput.textContent = `${Math.round(zoom * 100)}%`;
    zoomIn.disabled = zoom >= 6;
    zoomOut.disabled = zoom <= 1;
  };
  const fit = () => {
    if (!ready) return;
    base = Math.min(
      Math.max(1, stage.clientWidth - 32) / image.naturalWidth,
      Math.max(1, stage.clientHeight - 32) / image.naturalHeight,
      1
    );
    zoom = 1;
    panX = panY = 0;
    render();
  };
  const changeZoom = (value, x = 0, y = 0) => {
    if (!ready) return;
    const bounded = Math.max(1, Math.min(6, value));
    const ratio = bounded / zoom;
    panX = x - (x - panX) * ratio;
    panY = y - (y - panY) * ratio;
    zoom = bounded;
    render();
  };
  const failed = () => {
    clearTimeout(timer);
    ready = false;
    stage.classList.remove('is-loading');
    stage.classList.add('is-error');
    stage.setAttribute('aria-busy', 'false');
    message.textContent = '白板图片未能加载，请重试或打开原图。';
    message.hidden = false;
    retry.hidden = false;
    status.textContent = `${records[index].alt} / 加载失败`;
    zoomIn.disabled = zoomOut.disabled = true;
  };
  const load = (newIndex, updateHash = true) => {
    if (newIndex < 0 || newIndex >= records.length) return;
    clearTimeout(timer);
    index = newIndex;
    ready = false;
    pointers.clear();
    swipe = null;
    gesture = null;
    zoom = 1;
    panX = panY = 0;
    stage.classList.remove('is-error', 'is-dragging');
    stage.classList.add('is-loading');
    stage.setAttribute('aria-busy', 'true');
    message.textContent = '正在加载白板图片…';
    message.hidden = false;
    retry.hidden = true;
    select.selectedIndex = index;
    previous.disabled = index === 0;
    next.disabled = index === records.length - 1;
    zoomIn.disabled = zoomOut.disabled = true;
    zoomOutput.textContent = '100%';
    const record = records[index];
    original.href = record.link.href;
    description.textContent = record.text;
    image.alt = record.alt;
    status.textContent = `第 ${index + 1} / ${records.length} 页`;
    records.forEach((item, i) => {
      if (i === index) item.link.setAttribute('aria-current', 'page');
      else item.link.removeAttribute('aria-current');
    });
    // History replacement keeps Back useful between the detail and preview pages.
    if (updateHash) {
      try { window.history.replaceState(null, '', `#${record.id}`); } catch { /* Private WebViews may deny history writes. */ }
    }
    timer = window.setTimeout(failed, 20000);
    image.src = record.link.href;
  };
  image.addEventListener('load', () => {
    if (!image.naturalWidth || !image.naturalHeight) { failed(); return; }
    clearTimeout(timer);
    ready = true;
    stage.style.setProperty('--board-ratio', `${image.naturalWidth} / ${image.naturalHeight}`);
    stage.classList.remove('is-loading', 'is-error');
    stage.setAttribute('aria-busy', 'false');
    message.hidden = true;
    retry.hidden = true;
    status.textContent = `第 ${index + 1} / ${records.length} 页`;
    fit();
  });
  image.addEventListener('error', () => {
    stage.setAttribute('aria-busy', 'false');
    failed();
  });
  previous.addEventListener('click', () => load(index - 1));
  next.addEventListener('click', () => load(index + 1));
  select.addEventListener('change', () => load(select.selectedIndex));
  zoomIn.addEventListener('click', () => changeZoom(zoom + .25));
  zoomOut.addEventListener('click', () => changeZoom(zoom - .25));
  stage.addEventListener('dblclick', (event) => {
    event.preventDefault();
    if (zoom > 1) fit();
    else changeZoom(2);
  });
  retry.addEventListener('click', () => load(index, false));
  records.forEach((record, i) => record.link.addEventListener('click', (event) => {
    if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    load(i);
    stage.focus({ preventScroll: true });
  }));
  stage.addEventListener('keydown', (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    switch (event.key) {
      case '+': case '=': changeZoom(zoom + .25); break;
      case '-': case '_': changeZoom(zoom - .25); break;
      case '0': fit(); break;
      case 'ArrowLeft': load(index - 1); break;
      case 'ArrowRight': load(index + 1); break;
      case 'ArrowUp': panY += 50; render(); break;
      case 'ArrowDown': panY -= 50; render(); break;
      default: return;
    }
    event.preventDefault();
  });
  stage.addEventListener('wheel', (event) => {
    if (!ready) return;
    event.preventDefault();
    const rect = stage.getBoundingClientRect();
    changeZoom(zoom * (event.deltaY < 0 ? 1.1 : 1 / 1.1),
      event.clientX - rect.left - rect.width / 2, event.clientY - rect.top - rect.height / 2);
  }, { passive: false });
  stage.addEventListener('pointerdown', (event) => {
    if (!ready || (event.pointerType === 'mouse' && event.button !== 0)) return;
    stage.focus({ preventScroll: true });
    stage.setPointerCapture(event.pointerId);
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    gesture = null;
    if (pointers.size === 1 && event.pointerType === 'touch' && zoom === 1) {
      swipe = { x: event.clientX, y: event.clientY, time: performance.now() };
    } else swipe = null;
    stage.classList.add('is-dragging');
  });
  stage.addEventListener('pointermove', (event) => {
    const previousPoint = pointers.get(event.pointerId);
    if (!previousPoint || !ready) return;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pointers.size === 1) {
      if (event.pointerType === 'touch' && zoom === 1) {
        const dx = event.clientX - previousPoint.x;
        const dy = event.clientY - previousPoint.y;
        if (Math.abs(dy) > Math.abs(dx)) window.scrollBy(0, -dy);
        return;
      }
      panX += event.clientX - previousPoint.x;
      panY += event.clientY - previousPoint.y;
      render();
    } else if (pointers.size === 2) {
      const [a, b] = Array.from(pointers.values());
      const distance = Math.hypot(a.x - b.x, a.y - b.y);
      const x = (a.x + b.x) / 2;
      const y = (a.y + b.y) / 2;
      if (gesture && gesture.distance > 0) {
        panX += x - gesture.x;
        panY += y - gesture.y;
        const rect = stage.getBoundingClientRect();
        changeZoom(zoom * distance / gesture.distance,
          x - rect.left - rect.width / 2, y - rect.top - rect.height / 2);
      }
      gesture = { distance, x, y };
    }
  });
  ['pointerup', 'pointercancel', 'lostpointercapture'].forEach((type) => {
    stage.addEventListener(type, (event) => {
      if (type === 'pointerup' && swipe && pointers.size === 1 && zoom === 1) {
        const deltaX = event.clientX - swipe.x;
        const deltaY = event.clientY - swipe.y;
        if (performance.now() - swipe.time < 800 && Math.abs(deltaX) > 60
            && Math.abs(deltaX) > Math.abs(deltaY) * 1.5) {
          load(index + (deltaX < 0 ? 1 : -1));
        }
      }
      swipe = null;
      pointers.delete(event.pointerId);
      gesture = null;
      if (!pointers.size) stage.classList.remove('is-dragging');
    });
  });
  if (viewer.requestFullscreen && document.fullscreenEnabled) {
    fullscreen.hidden = false;
    fullscreen.addEventListener('click', async () => {
      try {
        if (document.fullscreenElement === viewer) await document.exitFullscreen();
        else await viewer.requestFullscreen();
      } catch {
        status.textContent = '当前浏览器无法进入全屏，可使用打开原图查看。';
      }
    });
    document.addEventListener('fullscreenchange', () => {
      fullscreen.textContent = document.fullscreenElement === viewer ? '退出全屏' : '全屏';
      fit();
    });
    viewer.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && document.fullscreenElement === viewer) {
        document.exitFullscreen().catch(() => {
          status.textContent = '退出全屏失败，请使用浏览器的退出全屏操作。';
        });
      }
    });
  }
  if (typeof window.ResizeObserver === 'function') {
    new ResizeObserver(fit).observe(stage);
  } else {
    window.addEventListener('resize', fit);
  }
  window.addEventListener('hashchange', () => {
    const found = records.findIndex((record) => `#${record.id}` === window.location.hash);
    if (found >= 0 && found !== index) load(found, false);
  });
  window.addEventListener('pagehide', () => clearTimeout(timer));
  // Only compact the fallback after all controls and handlers are ready.
  document.body.classList.add('board-enhanced');
  pages.classList.add('is-enhanced');
  pages.querySelectorAll('.board-page').forEach((figure) => {
    figure.id = `thumbnail-${figure.id}`;
  });
  viewer.hidden = false;
  const initial = records.findIndex((record) => `#${record.id}` === window.location.hash);
  load(initial < 0 ? 0 : initial, false);
})();
