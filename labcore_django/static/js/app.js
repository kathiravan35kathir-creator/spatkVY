(() => {
  const shell = document.querySelector('[data-app-shell]');
  const sidebar = document.querySelector('[data-sidebar]');
  const toggle = document.querySelector('[data-sidebar-toggle]');
  const drawerToggle = document.querySelector('[data-drawer-toggle]');
  const modal = document.querySelector('[data-modal]');
  const userButton = document.querySelector('[data-user-menu]');
  const userDropdown = document.querySelector('[data-user-dropdown]');
  const search = document.querySelector('#global-search');

  toggle?.addEventListener('click', () => {
    const collapsed = shell.classList.toggle('is-collapsed');
    toggle.setAttribute('aria-expanded', String(!collapsed));
    localStorage.setItem('labflow-sidebar', collapsed ? 'collapsed' : 'open');
  });
  if (localStorage.getItem('labflow-sidebar') === 'collapsed') shell?.classList.add('is-collapsed');
  drawerToggle?.addEventListener('click', () => {
    const open = shell.classList.toggle('drawer-open');
    drawerToggle.setAttribute('aria-expanded', String(open));
  });
  document.querySelectorAll('[data-drawer-close]').forEach(el => el.addEventListener('click', () => shell?.classList.remove('drawer-open')));
  document.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); search?.focus(); }
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) || event.target.isContentEditable;
    if (event.key === '/' && !typing && !event.ctrlKey && !event.metaKey) { event.preventDefault(); search?.focus(); }
    // Alt+S sale invoice, Alt+Q quotation, Alt+R receipt, Alt+P purchase bill, Alt+E expense, Alt+B quick sale (POS)
    if (event.altKey && !event.ctrlKey && !event.metaKey && document.body.dataset.shortcuts) {
      const target = JSON.parse(document.body.dataset.shortcuts)[event.key.toLowerCase()];
      if (target) { event.preventDefault(); window.location.href = target; }
    }
    if (event.key === 'Escape') { shell?.classList.remove('drawer-open'); if (modal && !modal.hidden) modal.hidden = true; if (userDropdown) userDropdown.hidden = true; }
  });
  userButton?.addEventListener('click', () => { userDropdown.hidden = !userDropdown.hidden; userButton.setAttribute('aria-expanded', String(!userDropdown.hidden)); });
  document.querySelectorAll('[data-modal-open], [data-demo-action]').forEach(button => button.addEventListener('click', () => { if (modal) modal.hidden = false; }));
  document.querySelectorAll('[data-modal-close]').forEach(button => button.addEventListener('click', () => { if (modal) modal.hidden = true; }));
  const confirmModal = document.querySelector('[data-confirm-modal]');
  document.querySelectorAll('[data-confirm-open]').forEach(button => button.addEventListener('click', () => { if (confirmModal) confirmModal.hidden = false; }));
  document.querySelectorAll('[data-confirm-close]').forEach(button => button.addEventListener('click', () => { if (confirmModal) confirmModal.hidden = true; }));
  sidebar?.querySelectorAll('a').forEach(link => link.addEventListener('click', () => shell?.classList.remove('drawer-open')));
  const gstToggle = document.querySelector('#id_gst_registered');
  const gstField = document.querySelector('[data-gst-field]');
  const shippingToggle = document.querySelector('#id_shipping_same_as_billing');
  const shippingFields = document.querySelector('[data-shipping-fields]');
  const syncConditionalFields = () => {
    if (gstToggle && gstField) {
      gstField.hidden = !gstToggle.checked;
      const input = gstField.querySelector('input'); if (input) input.disabled = !gstToggle.checked;
    }
    if (shippingToggle && shippingFields) {
      shippingFields.hidden = shippingToggle.checked;
      shippingFields.querySelectorAll('input,select,textarea').forEach(input => { input.disabled = shippingToggle.checked; });
    }
  };
  gstToggle?.addEventListener('change', syncConditionalFields);
  shippingToggle?.addEventListener('change', syncConditionalFields);
  syncConditionalFields();
})();

// Confirmation for destructive buttons (CSP-safe replacement for inline onclick).
document.addEventListener('click', (event) => {
  const button = event.target.closest('[data-confirm]');
  if (button && !window.confirm(button.dataset.confirm)) event.preventDefault();
});

// Live dashboard: re-fetch the fragment every N ms while the tab is visible. On the dashboard's test pipeline it also
// keeps the wire animation smooth across refreshes, highlights tests that moved stage, announces them, and ticks the clock.
(() => {
  const host = document.querySelector('[data-live-url]');
  if (!host) return;
  const url = host.dataset.liveUrl; const every = Number(host.dataset.liveInterval || 15000);
  const FLOW_CYCLE = 2.4 * 1.2 * 10; // a common multiple of the wire animations (2.4 s and 1.2 s), in seconds
  let lastUpdate = Date.now();
  const toasts = (() => { const box = document.createElement('div'); box.className = 'flow-toasts'; box.setAttribute('role', 'status'); box.setAttribute('aria-live', 'polite'); document.body.appendChild(box); return box; })();
  const toast = (title, detail) => {
    const el = document.createElement('div'); el.className = 'flow-toast';
    const text = document.createElement('div'); const b = document.createElement('b'); b.textContent = title; const s = document.createElement('small'); s.textContent = detail;
    text.append(b, s); el.append(text); toasts.appendChild(el);
    while (toasts.children.length > 4) toasts.firstElementChild.remove();
    setTimeout(() => { el.classList.add('is-leaving'); setTimeout(() => el.remove(), 450); }, 6500);
  };
  const snapshot = () => {
    const jobs = new Map(); const counts = new Map();
    host.querySelectorAll('[data-job]').forEach(chip => jobs.set(chip.dataset.job, { stage: chip.closest('[data-stage]')?.dataset.stage, name: chip.dataset.name }));
    host.querySelectorAll('[data-stage] [data-count]').forEach(c => counts.set('stage:' + c.closest('[data-stage]').dataset.stage, Number(c.dataset.count)));
    host.querySelectorAll('a.metric-card').forEach(card => counts.set('card:' + card.getAttribute('href'), Number(card.querySelector('strong')?.textContent) || 0));
    return { jobs, counts };
  };
  const countUp = (el, from, to) => {
    if (!Number.isFinite(from) || !Number.isFinite(to) || from === to) return;
    el.classList.remove('is-bumped'); void el.offsetWidth; el.classList.add('is-bumped');
    const t0 = performance.now(), dur = 700;
    const step = now => { const k = Math.min((now - t0) / dur, 1); el.textContent = Math.round(from + (to - from) * k); if (k < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  };
  const stageLabel = key => host.querySelector(`[data-stage="${key}"] .flow-node__label`)?.textContent || key;
  const refresh = async () => {
    if (document.hidden) return;
    try {
      const response = await fetch(url, { headers: { 'X-Requested-With': 'fetch' }, credentials: 'same-origin' });
      if (!response.ok || response.redirected) return;
      const html = await response.text();
      const before = snapshot();
      host.style.setProperty('--flow-delay', `-${((performance.now() / 1000) % FLOW_CYCLE).toFixed(3)}s`);
      host.innerHTML = html;
      lastUpdate = Date.now(); tick();
      const after = snapshot();
      if (before.jobs.size || before.counts.size) {
        after.jobs.forEach((now, id) => {
          const was = before.jobs.get(id);
          if (was && was.stage === now.stage) return;
          const chip = host.querySelector(`[data-job="${id}"]`); chip?.classList.add('is-arrived');
          const wire = host.querySelector(`[data-wire="${now.stage}"]`);
          if (wire) { wire.classList.add('is-hot'); setTimeout(() => wire.classList.remove('is-hot'), 2600); }
          toast(now.name, was ? `${stageLabel(was.stage)} → ${stageLabel(now.stage)}` : `New in ${stageLabel(now.stage)}`);
        });
        host.querySelectorAll('[data-stage] [data-count]').forEach(c => countUp(c, before.counts.get('stage:' + c.closest('[data-stage]').dataset.stage), Number(c.dataset.count)));
        host.querySelectorAll('a.metric-card').forEach(card => { const el = card.querySelector('strong'); if (el) countUp(el, before.counts.get('card:' + card.getAttribute('href')), Number(el.textContent)); });
      }
    } catch (e) { /* offline: keep last view */ }
  };
  const tick = () => {
    const el = host.querySelector('[data-updated-ago]'); if (!el) return;
    const s = Math.max(0, Math.round((Date.now() - lastUpdate) / 1000));
    el.textContent = s < 3 ? 'Updated just now' : s < 60 ? `Updated ${s} s ago` : `Updated ${Math.floor(s / 60)} min ago`;
  };
  setInterval(refresh, every);
  setInterval(tick, 1000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
})();

// A form that came back with problems: say so at the top and take the user to the first one, so a missed
// required field (e.g. no supplier chosen) is never silent.
(() => {
  const first = document.querySelector('form .field--error, form .errorlist, form td .errorlist');
  if (!first) return;
  const form = first.closest('form');
  if (form && !form.querySelector('.alert--error')) {
    const note = document.createElement('div');
    note.className = 'alert alert--error';
    note.setAttribute('role', 'alert');
    note.textContent = 'Not saved yet. Please check the field marked in red below.';
    form.prepend(note);
  }
  first.scrollIntoView({ behavior: 'smooth', block: 'center' });
  const input = (first.matches('.field--error') ? first : first.closest('td, .field') || first).querySelector('input:not([type=hidden]), select, textarea');
  input?.focus({ preventScroll: true });
})();

// Settings → Screen and text size: show the choice live before saving.
document.querySelectorAll('[data-size-choice]').forEach((radio) => radio.addEventListener('change', () => {
  document.documentElement.dataset.textSize = radio.value;
  document.querySelectorAll('.size-option').forEach((o) => o.classList.toggle('is-current', o.dataset.size === radio.value));
}));

// Settings → Templates editor: the preview follows every change (no need to press a button).
(() => {
  const form = document.querySelector('[data-live-preview]');
  if (!form) return;
  const button = form.querySelector('[data-preview-button]');
  const frame = document.querySelector('iframe[name="tpl-preview"]');
  const status = document.querySelector('[data-preview-status]');
  if (!button || !frame) return;
  let timer; let scroll = 0;
  const refresh = () => {
    try { scroll = frame.contentWindow.scrollY; } catch (e) { scroll = 0; }
    if (status) status.textContent = 'Updating preview…';
    form.requestSubmit(button);
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(refresh, 350); };
  form.addEventListener('input', later);
  form.addEventListener('change', later);
  frame.addEventListener('load', () => {
    try { frame.contentWindow.scrollTo(0, scroll); } catch (e) { /* not ready */ }
    if (status) status.textContent = 'Live preview with sample data. Press Save to keep your changes.';
  });
  form.querySelectorAll('[data-swatch]').forEach((swatch) => swatch.addEventListener('click', () => {
    const input = document.getElementById(swatch.dataset.target);
    if (!input) return;
    input.value = swatch.dataset.swatch;
    input.dispatchEvent(new Event('input', { bubbles: true }));
  }));
})();

// Settings → Templates → Choose design: click a design to see it large beside the list.
(() => {
  const gallery = document.querySelector('[data-gallery]');
  if (!gallery) return;
  const frame = gallery.querySelector('[data-gallery-frame]');
  const name = gallery.querySelector('[data-gallery-name]');
  const edit = gallery.querySelector('[data-gallery-edit]');
  const makeDefault = gallery.querySelector('[data-gallery-default]');
  const inUse = gallery.querySelector('[data-gallery-inuse]');
  gallery.querySelectorAll('.gallery__card').forEach((card) => card.addEventListener('click', () => {
    gallery.querySelectorAll('.gallery__card').forEach((c) => { c.classList.toggle('is-selected', c === card); c.setAttribute('aria-selected', c === card ? 'true' : 'false'); });
    frame.src = card.dataset.preview;
    name.textContent = card.dataset.name;
    edit.href = card.dataset.edit;
    if (makeDefault) { makeDefault.action = card.dataset.default; makeDefault.hidden = !!card.dataset.inUse; }
    if (inUse) inUse.hidden = !card.dataset.inUse;
    history.replaceState(null, '', `?selected=${card.dataset.edit.split('/').filter(Boolean).pop()}`);
  }));
})();

// Template thumbnails: shrink the A4 preview to the card's width.
(() => {
  const thumbs = document.querySelectorAll('.tpl-thumb');
  if (!thumbs.length || !('ResizeObserver' in window)) return;
  const fit = (el) => el.style.setProperty('--thumb-scale', (el.clientWidth / 794).toFixed(4));
  const observer = new ResizeObserver((entries) => entries.forEach((e) => fit(e.target)));
  thumbs.forEach((el) => { fit(el); observer.observe(el); });
})();

// Sidebar menu: keep its scroll position when a menu link opens a new page, so the menu does not jump back to the
// top. If there is no saved position (first visit, new tab), bring the open page's item into view instead.
(() => {
  const list = document.querySelector('.sidebar .nav-list');
  if (!list) return;
  const KEY = 'sparkvy-menu-scroll';
  let saved = null;
  try { saved = sessionStorage.getItem(KEY); } catch (e) { /* storage blocked */ }
  const active = list.querySelector('.nav-item.is-active');
  if (saved !== null) list.scrollTop = Number(saved) || 0;
  if (active) {
    const a = active.getBoundingClientRect(); const l = list.getBoundingClientRect();
    if (a.top < l.top || a.bottom > l.bottom) active.scrollIntoView({ block: 'center' });
  }
  const remember = () => { try { sessionStorage.setItem(KEY, String(list.scrollTop)); } catch (e) { /* storage blocked */ } };
  list.addEventListener('scroll', remember, { passive: true });
  list.addEventListener('click', remember);
  window.addEventListener('pagehide', remember);
})();

// Read-only link boxes: one click selects the whole link for copying.
document.querySelectorAll('[data-select-on-focus]').forEach(input => input.addEventListener('focus', () => input.select()));

// Sidebar sections fold away. The section holding the open page is opened by the server; the others remember what each
// person last chose (on this computer). When the menu is collapsed to icons, every section shows its icons.
(() => {
  const shell = document.querySelector('[data-app-shell]');
  const groups = [...document.querySelectorAll('[data-nav-group]')];
  if (!groups.length) return;
  const KEY = 'sparkvy-nav-open';
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { saved = {}; }
  const hasActive = (g) => !!g.querySelector('.nav-item.is-active');
  const apply = () => {
    const collapsed = shell?.classList.contains('is-collapsed');
    groups.forEach((g) => { g.open = collapsed || hasActive(g) || saved[g.dataset.navGroup] === true; });
  };
  apply();
  groups.forEach((g) => g.addEventListener('toggle', () => {
    if (shell?.classList.contains('is-collapsed') || hasActive(g)) return;
    saved[g.dataset.navGroup] = g.open;
    try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) { /* storage blocked */ }
  }));
  document.querySelector('[data-sidebar-toggle]')?.addEventListener('click', () => setTimeout(apply, 0));
})();

// Loading feedback: a thin line at the top while the next page loads, and a spinner on the button that saved a form,
// so a slow save never looks stuck and nobody presses twice. The button is NOT disabled (that would drop its
// name/value, which tells the server e.g. "save draft" from "issue"). Downloads never leave the page, so everything
// resets after a few seconds, and when the browser shows a page again from its back/forward cache.
(() => {
  const bar = document.createElement('div');
  bar.className = 'page-progress'; bar.setAttribute('aria-hidden', 'true');
  document.body.appendChild(bar);
  let timer = null;
  const reset = () => {
    clearTimeout(timer);
    bar.classList.remove('is-on');
    document.querySelectorAll('.is-busy').forEach((el) => { el.classList.remove('is-busy'); el.removeAttribute('aria-busy'); });
    document.querySelectorAll('form[data-busy]').forEach((f) => delete f.dataset.busy);
  };
  const start = (button) => {
    bar.classList.add('is-on');
    if (button) { button.classList.add('is-busy'); button.setAttribute('aria-busy', 'true'); }
    clearTimeout(timer); timer = setTimeout(reset, 9000);
  };
  const isDownload = (url) => /export|download|\.pdf|\.xlsx|\.csv|\/pdf\b|print|label/i.test(url || '');

  document.addEventListener('submit', (event) => {
    const form = event.target;
    const button = event.submitter;
    if (form.dataset.busy) { event.preventDefault(); return; }   // second click while the first save is running
    if (form.target && form.target !== '_self') return;
    if (form.hasAttribute('data-no-busy') || button?.hasAttribute('data-no-busy') || button?.formTarget) return;
    const action = button?.formAction || form.action;
    setTimeout(() => {                                            // let page scripts cancel the submit first
      if (event.defaultPrevented) return;
      if (isDownload(action)) return;
      form.dataset.busy = '1';
      start(button && button.matches('button, input[type=submit]') ? button : null);
    }, 0);
  });

  document.addEventListener('click', (event) => {
    const link = event.target.closest('a[href]');
    if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (link.target && link.target !== '_self') return;
    if (link.hasAttribute('download') || link.hasAttribute('data-no-busy') || isDownload(link.href)) return;
    const url = new URL(link.href, location.href);
    if (url.origin !== location.origin || (url.pathname === location.pathname && url.search === location.search)) return;
    start(null);
  });
  window.addEventListener('pageshow', reset);
})();
