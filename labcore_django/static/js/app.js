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

// Live dashboard: re-fetch the fragment every N ms while the tab is visible.
(() => {
  const host = document.querySelector('[data-live-url]');
  if (!host) return;
  const url = host.dataset.liveUrl; const every = Number(host.dataset.liveInterval || 15000);
  const refresh = async () => {
    if (document.hidden) return;
    try {
      const response = await fetch(url, { headers: { 'X-Requested-With': 'fetch' }, credentials: 'same-origin' });
      if (response.ok && !response.redirected) host.innerHTML = await response.text();
    } catch (e) { /* offline: keep last view */ }
  };
  setInterval(refresh, every);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
})();
