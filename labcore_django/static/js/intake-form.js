// Public sample form: add/remove materials and tests by cloning server-rendered <template>s.
(() => {
  const form = document.querySelector('[data-intake-form]');
  if (!form) return;
  const materials = form.querySelector('[data-materials]');
  let nextMaterial = Number(form.dataset.nextMaterial || 0);

  const renumber = () => materials.querySelectorAll('[data-material]').forEach((el, i) => {
    const n = el.querySelector('[data-material-number]'); if (n) n.textContent = String(i + 1);
  });
  const fromTemplate = (tpl, map) => {
    let html = tpl.innerHTML;
    for (const [k, v] of Object.entries(map)) html = html.split(k).join(v);
    const wrap = document.createElement('div'); wrap.innerHTML = html.trim();
    return wrap.firstElementChild;
  };
  const addTest = (material) => {
    const select = material.querySelector('[data-add-test-select]');
    if (!select.value) { select.focus(); return; }
    const tpl = document.querySelector(`template[data-test-template="${CSS.escape(select.value)}"]`);
    if (!tpl) return;
    const m = material.dataset.index; const j = material.dataset.nextTest || '0';
    material.dataset.nextTest = String(Number(j) + 1);
    const block = fromTemplate(tpl, { '__P__': `m${m}t${j}`, '__M__': m, '__J__': j });
    material.querySelector('[data-tests]').appendChild(block);
    select.value = '';
    block.querySelector('input:not([type=hidden]),select,textarea')?.focus();
  };
  form.addEventListener('click', (event) => {
    const target = event.target;
    if (target.matches('[data-add-test]')) addTest(target.closest('[data-material]'));
    if (target.matches('[data-remove-test]')) target.closest('[data-test-block]').remove();
    if (target.matches('[data-remove-material]')) { target.closest('[data-material]').remove(); renumber(); }
    if (target.matches('[data-add-material]')) {
      const tpl = document.querySelector('template[data-material-template]');
      const block = fromTemplate(tpl, { '__M__': String(nextMaterial) });
      nextMaterial += 1;
      materials.appendChild(block); renumber();
      block.querySelector('input:not([type=hidden])')?.focus();
    }
  });
  let submitting = false;
  form.addEventListener('submit', (event) => {
    if (submitting) { event.preventDefault(); return; }
    submitting = true;
    const btn = form.querySelector('button[type=submit]'); if (btn) { btn.disabled = true; btn.textContent = 'Submitting…'; }
  });
})();
