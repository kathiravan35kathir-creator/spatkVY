/* Expense form: the category fills its usual GST; shows the tax split; Ctrl+Enter saves. Preview only. */
(function () {
  'use strict';
  const form = document.querySelector('[data-expense-form]');
  if (!form) return;
  const cats = JSON.parse(document.getElementById('category-data').textContent || '{}');
  const $ = (name) => form.querySelector(`[name="${name}"]`);
  const category = $('category'), amount = $('amount'), gst = $('gst_rate'), incl = $('amount_includes_tax'), preview = form.querySelector('[data-gst-preview]');
  const inr = (n) => n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  function show() {
    if (!gst || !preview) return;
    const a = parseFloat(amount.value) || 0, r = parseFloat(gst.value) || 0;
    if (!a || !r) { preview.textContent = r ? '' : 'No GST on this entry.'; return; }
    const value = incl && incl.checked ? a / (1 + r / 100) : a;
    const tax = Math.round(value * r) / 100;
    preview.textContent = `Value ₹${inr(value)} + GST ₹${inr(tax)} = ₹${inr(value + tax)}`;
  }
  if (category) category.addEventListener('change', () => {
    const c = cats[category.value];
    if (c && gst && [...gst.options].some((o) => o.value === c.gst)) gst.value = c.gst;
    show();
  });
  [amount, gst, incl].forEach((el) => el && el.addEventListener('input', show));
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); form.querySelector('[data-save]').click(); }
  });
  show();
})();
