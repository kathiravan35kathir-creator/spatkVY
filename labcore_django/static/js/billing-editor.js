/* SparkVy Billing: document editor. Preview only; the server recalculates every amount on save. */
(function () {
  'use strict';
  const form = document.querySelector('[data-billing-editor]');
  if (!form) return;
  const items = JSON.parse(document.getElementById('item-data').textContent || '{}');
  const parties = JSON.parse(document.getElementById('party-data').textContent || '{}');
  const companyState = form.dataset.companyState;
  const chargesGst = form.dataset.chargesGst === '1';
  const body = form.querySelector('[data-lines]');
  const template = form.querySelector('[data-line-template]');
  const total = form.querySelector('input[name="lines-TOTAL_FORMS"]');
  const initial = form.querySelector('input[name="lines-INITIAL_FORMS"]');
  const customer = form.querySelector('select[name="customer"], select[name="supplier"]');
  const purchase = form.dataset.priceMode === 'purchase';
  const reverseCharge = form.querySelector('input[name="reverse_charge"]');
  const inclusive = form.querySelector('input[name="price_includes_tax"]');
  const billDiscount = form.querySelector('input[name="bill_discount"]');
  const hint = form.querySelector('[data-pos-hint]');

  const num = (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : 0; };
  const r2 = (n) => Math.round((n + Number.EPSILON) * 100) / 100;
  const inr = (n) => n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const field = (row, name) => row.querySelector(`[name$="-${name}"]`);

  function party() { return customer && parties[customer.value] || null; }

  function placeOfSupply() {
    const p = party();
    if (!p) return companyState;
    return (p.gstin && p.gstin.slice(0, 2)) || p.state || companyState;
  }

  function renumber() {
    const rows = body.querySelectorAll('[data-line]');
    rows.forEach((row, i) => {
      row.querySelectorAll('input, select, textarea').forEach((el) => {
        ['name', 'id'].forEach((attr) => {
          const value = el.getAttribute(attr);
          if (value) el.setAttribute(attr, value.replace(/lines-(\d+|__prefix__)-/, `lines-${i}-`));
        });
      });
    });
    total.value = rows.length;
    if (initial) initial.value = 0;
  }

  function addLine(focus) {
    const html = template.innerHTML.replace(/__prefix__/g, String(body.querySelectorAll('[data-line]').length));
    body.insertAdjacentHTML('beforeend', html);
    renumber();
    const row = body.lastElementChild;
    if (focus) (field(row, 'item') || field(row, 'description')).focus();
    recalc();
    return row;
  }

  function fillFromItem(row) {
    const data = items[field(row, 'item').value];
    if (!data) return;
    const p = party();
    const price = purchase ? data.purchase : (p && p.category === 'academy' ? data.academy : data.industry);
    const desc = field(row, 'description');
    if (!desc.value || desc.dataset.auto === '1') { desc.value = data.name; desc.dataset.auto = '1'; }
    field(row, 'sac_hsn').value = data.sac || '';
    field(row, 'rate').value = price;
    field(row, 'unit').value = data.unit || 'nos';
    const gst = field(row, 'gst_rate');
    if ([...gst.options].some((o) => o.value === data.gst)) gst.value = data.gst;
  }

  function recalc() {
    const interstate = placeOfSupply() !== companyState;
    const incl = inclusive && inclusive.checked;
    const rcm = reverseCharge && reverseCharge.checked;
    // An unregistered supplier charges no GST (unless we pay it under reverse charge).
    const taxed = chargesGst && (!purchase || rcm || !!(party() && party().gstin));
    const rows = [...body.querySelectorAll('[data-line]')].map((row) => {
      const gross = r2(num(field(row, 'qty').value) * num(field(row, 'rate').value));
      const value = r2(gross - r2(gross * num(field(row, 'discount_pct').value) / 100));
      return { row, value, rate: taxed ? num(field(row, 'gst_rate').value) : 0 };
    });
    const sum = rows.reduce((s, r) => s + r.value, 0);
    const discount = Math.min(num(billDiscount && billDiscount.value), sum);
    const t = { taxable: 0, cgst: 0, sgst: 0, igst: 0 };
    rows.forEach((r) => {
      const net = sum ? r2(r.value - discount * r.value / sum) : 0;
      const taxable = incl && r.rate ? r2(net / (1 + r.rate / 100)) : net;
      let lineTax = 0;
      if (interstate) { const i = r2(taxable * r.rate / 100); t.igst += i; lineTax = i; }
      else { const c = r2(taxable * r.rate / 200); t.cgst += c; t.sgst += c; lineTax = 2 * c; }
      t.taxable += taxable;
      r.row.querySelector('[data-line-total]').textContent = inr(taxable + lineTax);
    });
    const before = rcm ? t.taxable : t.taxable + t.cgst + t.sgst + t.igst;
    const grand = Math.round(before);
    const set = (k, v) => { const el = form.querySelector(`[data-sum="${k}"]`); if (el) el.textContent = inr(v); };
    set('taxable', t.taxable); set('cgst', t.cgst); set('sgst', t.sgst); set('igst', t.igst);
    set('round', grand - before); set('total', grand);
    form.querySelectorAll('[data-row-intra]').forEach((el) => { el.hidden = interstate; });
    form.querySelectorAll('[data-row-inter]').forEach((el) => { el.hidden = !interstate; });
    if (hint) {
      const p = party();
      if (purchase) {
        hint.textContent = p ? `Supplier state ${placeOfSupply()} · ${!taxed ? 'no GST (supplier not registered)' : interstate ? 'IGST (other state)' : 'CGST + SGST (same state)'}${rcm ? ' · reverse charge: you pay the GST' : ''}` : 'Choose a supplier to see the tax type.';
      } else hint.textContent = p ? `${p.category === 'academy' ? 'Academy' : 'Industry'} prices · place of supply ${placeOfSupply()} · ${interstate ? 'IGST (other state)' : 'CGST + SGST (same state)'}` : 'Choose a customer to see the tax type.';
    }
  }

  body.addEventListener('change', (e) => {
    const row = e.target.closest('[data-line]');
    if (row && e.target.name && e.target.name.endsWith('-item')) fillFromItem(row);
    recalc();
  });
  body.addEventListener('input', (e) => {
    if (e.target.name && e.target.name.endsWith('-description')) e.target.dataset.auto = '0';
    recalc();
  });
  body.addEventListener('click', (e) => {
    const button = e.target.closest('[data-remove-line]');
    if (!button) return;
    if (body.querySelectorAll('[data-line]').length === 1) { addLine(false); }
    button.closest('[data-line]').remove();
    renumber();
    recalc();
  });
  form.querySelector('[data-add-line]').addEventListener('click', () => addLine(true));
  // Additional charges (freight, packing…) are ordinary lines with their own SAC and GST, so GST returns include them.
  const chargePicker = form.querySelector('[data-add-charge]');
  if (chargePicker) chargePicker.addEventListener('change', () => {
    if (!chargePicker.value) return;
    const [desc, sac, gst] = chargePicker.value.split('|');
    const rows = body.querySelectorAll('[data-line]');
    const last = rows[rows.length - 1];
    const row = last && !field(last, 'item').value && !field(last, 'description').value ? last : addLine(false);
    field(row, 'description').value = desc;
    field(row, 'sac_hsn').value = sac;
    field(row, 'qty').value = 1;
    const unit = field(row, 'unit'); if (unit) unit.value = 'nos';
    const rate = field(row, 'gst_rate'); if ([...rate.options].some((o) => o.value === gst)) rate.value = gst;
    chargePicker.value = '';
    field(row, 'rate').focus();
    field(row, 'rate').select();
    recalc();
  });
  [customer, inclusive, billDiscount, reverseCharge].forEach((el) => el && el.addEventListener('input', recalc));
  if (customer) customer.addEventListener('change', () => {
    body.querySelectorAll('[data-line]').forEach((row) => { if (field(row, 'item').value) fillFromItem(row); });
    recalc();
  });
  form.addEventListener('submit', renumber);
  document.addEventListener('keydown', (e) => {
    if (e.altKey && (e.key === 'n' || e.key === 'N')) { e.preventDefault(); addLine(true); }
    if ((e.ctrlKey || e.metaKey) && (e.key === 's' || e.key === 'S')) { e.preventDefault(); form.querySelector('[data-save-draft]').click(); }
  });
  renumber();
  recalc();
})();
