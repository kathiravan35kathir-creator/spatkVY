// Quick sale (POS): scan or search items, keep a cart, post it as JSON with the form. No outside libraries.
(function () {
  const form = document.querySelector("[data-pos]");
  if (!form) return;
  const search = form.querySelector("[data-pos-search]");
  const results = form.querySelector("[data-pos-results]");
  const tbody = form.querySelector("[data-pos-lines]");
  const totalEl = form.querySelector("[data-pos-total]");
  const taxEl = form.querySelector("[data-pos-tax]");
  const inclusive = form.querySelector("[data-pos-inclusive]");
  const lookup = form.dataset.lookup;
  const cart = [];
  const money = (n) => "₹" + n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  let found = [];
  let timer = null;

  function add(item) {
    const existing = cart.find((r) => r.id === item.id);
    if (existing) existing.qty += 1;
    else cart.push({ id: item.id, name: item.name, rate: parseFloat(item.rate) || 0, gst: parseFloat(item.gst) || 0, qty: 1, disc: 0, stock: item.stock });
    search.value = "";
    results.hidden = true;
    render();
    search.focus();
  }

  function render() {
    tbody.innerHTML = "";
    let total = 0, tax = 0;
    cart.forEach((row, i) => {
      const gross = row.qty * row.rate * (1 - row.disc / 100);
      const taxable = inclusive.checked ? gross / (1 + row.gst / 100) : gross;
      const lineTax = taxable * row.gst / 100;
      total += taxable + lineTax;
      tax += lineTax;
      const tr = document.createElement("tr");
      const low = row.stock !== null && row.stock !== undefined && row.qty > parseFloat(row.stock);
      tr.innerHTML = `<td><b></b><small></small></td>
        <td class="money"><input type="number" min="0.001" step="any" value="${row.qty}" aria-label="Quantity" data-f="qty"></td>
        <td class="money"><input type="number" min="0" step="0.01" value="${row.rate}" aria-label="Rate" data-f="rate"></td>
        <td class="money"><input type="number" min="0" max="100" step="0.01" value="${row.disc}" aria-label="Discount percent" data-f="disc"></td>
        <td class="money">${row.gst}%</td><td class="money">${money(taxable + lineTax)}</td>
        <td><button type="button" class="icon-button" aria-label="Remove">×</button></td>`;
      tr.querySelector("b").textContent = row.name;
      tr.querySelector("small").textContent = row.stock === null || row.stock === undefined ? "" : (low ? `Only ${row.stock} in stock` : `${row.stock} in stock`);
      if (low) tr.querySelector("small").classList.add("overdue");
      tr.querySelectorAll("input").forEach((input) => input.addEventListener("change", () => { row[input.dataset.f] = parseFloat(input.value) || 0; render(); }));
      tr.querySelector("button").addEventListener("click", () => { cart.splice(i, 1); render(); });
      tbody.appendChild(tr);
    });
    if (!cart.length) tbody.innerHTML = '<tr data-empty><td colspan="7"><div class="table-empty">Nothing added yet.</div></td></tr>';
    totalEl.textContent = money(Math.round(total * 100) / 100);
    taxEl.textContent = tax ? `includes GST ${money(Math.round(tax * 100) / 100)}` : "";
    form.querySelector("[data-pos-cart]").value = JSON.stringify(cart.map((r) => ({ id: r.id, qty: r.qty, rate: r.rate, disc: r.disc })));
  }

  async function query(params) {
    const response = await fetch(`${lookup}?${new URLSearchParams(params)}`, { headers: { Accept: "application/json" } });
    return response.ok ? (await response.json()).items : [];
  }

  function show(items) {
    found = items;
    results.innerHTML = "";
    items.forEach((item, i) => {
      const li = document.createElement("li");
      li.tabIndex = -1;
      li.textContent = `${item.name} · ₹${item.rate}${item.stock !== null ? ` · ${item.stock} in stock` : ""}`;
      li.addEventListener("mousedown", (e) => { e.preventDefault(); add(found[i]); });
      results.appendChild(li);
    });
    results.hidden = !items.length;
  }

  search.addEventListener("input", () => {
    clearTimeout(timer);
    const q = search.value.trim();
    if (q.length < 2) { results.hidden = true; return; }
    timer = setTimeout(async () => show(await query({ q })), 180);
  });

  search.addEventListener("keydown", async (e) => {
    if (e.key === "Escape") { search.value = ""; results.hidden = true; }
    if (e.key !== "Enter") return;
    e.preventDefault();
    const code = search.value.trim();
    if (!code) return;
    const exact = await query({ code });            // barcode scanners type the code then Enter
    if (exact.length) return add(exact[0]);
    if (found.length) return add(found[0]);
    show(await query({ q: code }));
  });

  inclusive.addEventListener("change", render);
  document.addEventListener("keydown", (e) => {
    if (e.key === "F2") { e.preventDefault(); search.focus(); }
    if (e.key === "F9") { e.preventDefault(); form.requestSubmit(); }
  });
  form.addEventListener("submit", (e) => {
    if (!cart.length) { e.preventDefault(); search.focus(); }
  });
})();
