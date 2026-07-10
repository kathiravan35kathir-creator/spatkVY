"use client";

import { useMemo, useState } from "react";

const nav = [
  ["Overview", "⌂"], ["Laboratory", "⌬"], ["Billing", "▣"], ["Inventory", "◫"],
  ["Customers", "◎"], ["Purchases", "⇄"], ["Accounts", "₹"], ["Reports", "▥"],
] as const;

const samples = [
  { id: "SMP-260710-018", customer: "Greenfield Organics", type: "Soil", test: "NPK Analysis", status: "Testing", due: "Today", initials: "AK" },
  { id: "SMP-260710-017", customer: "AquaPure Systems", type: "Water", test: "Drinking Water Panel", status: "Verification", due: "Today", initials: "RS" },
  { id: "SMP-260709-052", customer: "Harvest Foods Pvt Ltd", type: "Food", test: "Nutrition Analysis", status: "Registered", due: "12 Jul", initials: "—" },
  { id: "SMP-260709-049", customer: "Sri Ganesh Chemicals", type: "Chemical", test: "Purity & Composition", status: "Approved", due: "Completed", initials: "VM" },
];

const inventory = [
  { name: "Sulphuric Acid 98%", sku: "CHM-0041", stock: "3.5 L", level: 18 },
  { name: "Whatman Filter Paper", sku: "CON-0128", stock: "2 boxes", level: 22 },
  { name: "pH Buffer Solution 7.0", sku: "CHM-0082", stock: "4 bottles", level: 31 },
];

type ModuleKey = "Laboratory" | "Billing" | "Inventory" | "Customers" | "Purchases" | "Accounts" | "Reports" | "Settings";
type ModuleRow = Record<string, string>;

const moduleConfig: Record<Exclude<ModuleKey, "Reports" | "Settings">, { description: string; addLabel: string; columns: string[]; rows: ModuleRow[] }> = {
  Laboratory: { description: "Register samples, assign technicians and track test progress.", addLabel: "Register Sample", columns: ["Sample ID", "Customer", "Sample Type", "Test", "Status", "Due Date"], rows: [
    { "Sample ID": "SMP-260710-018", Customer: "Greenfield Organics", "Sample Type": "Soil", Test: "NPK Analysis", Status: "Testing", "Due Date": "10 Jul 2026" },
    { "Sample ID": "SMP-260710-017", Customer: "AquaPure Systems", "Sample Type": "Water", Test: "Drinking Water Panel", Status: "Verification", "Due Date": "10 Jul 2026" },
    { "Sample ID": "SMP-260709-052", Customer: "Harvest Foods Pvt Ltd", "Sample Type": "Food", Test: "Nutrition Analysis", Status: "Registered", "Due Date": "12 Jul 2026" },
  ]},
  Billing: { description: "Create GST invoices, record payments and print customer copies.", addLabel: "New Invoice", columns: ["Invoice No", "Customer", "Invoice Date", "Amount", "GST", "Status"], rows: [
    { "Invoice No": "INV-2026-0184", Customer: "AquaPure Systems", "Invoice Date": "10 Jul 2026", Amount: "Rs. 24,780", GST: "18%", Status: "Paid" },
    { "Invoice No": "INV-2026-0183", Customer: "Greenfield Organics", "Invoice Date": "10 Jul 2026", Amount: "Rs. 14,160", GST: "18%", Status: "Unpaid" },
    { "Invoice No": "INV-2026-0182", Customer: "Harvest Foods Pvt Ltd", "Invoice Date": "09 Jul 2026", Amount: "Rs. 38,940", GST: "18%", Status: "Part Paid" },
  ]},
  Inventory: { description: "Manage chemicals, equipment, consumables and stock movements.", addLabel: "Add Product", columns: ["SKU", "Product", "Category", "In Stock", "Reorder Level", "Status"], rows: [
    { SKU: "CHM-0041", Product: "Sulphuric Acid 98%", Category: "Chemicals", "In Stock": "3.5 L", "Reorder Level": "10 L", Status: "Low Stock" },
    { SKU: "CON-0128", Product: "Whatman Filter Paper", Category: "Consumables", "In Stock": "2 boxes", "Reorder Level": "8 boxes", Status: "Low Stock" },
    { SKU: "EQP-0023", Product: "Digital pH Meter", Category: "Equipment", "In Stock": "7 units", "Reorder Level": "3 units", Status: "Available" },
  ]},
  Customers: { description: "Maintain customer contacts, GST details and billing history.", addLabel: "Add Customer", columns: ["Customer ID", "Company", "Contact Person", "Phone", "GSTIN", "Balance"], rows: [
    { "Customer ID": "CUS-00128", Company: "Greenfield Organics", "Contact Person": "Anand Kumar", Phone: "+91 98765 23410", GSTIN: "33ABCDE1234F1Z5", Balance: "Rs. 14,160" },
    { "Customer ID": "CUS-00127", Company: "AquaPure Systems", "Contact Person": "R. Suresh", Phone: "+91 98401 88221", GSTIN: "33AACCA4421G1Z3", Balance: "Rs. 0" },
  ]},
  Purchases: { description: "Create supplier purchases and receive stock into inventory.", addLabel: "New Purchase", columns: ["Purchase No", "Supplier", "Date", "Items", "Total", "Status"], rows: [
    { "Purchase No": "PUR-2026-0091", Supplier: "LabChem India", Date: "08 Jul 2026", Items: "12", Total: "Rs. 48,520", Status: "Received" },
    { "Purchase No": "PUR-2026-0090", Supplier: "Scientific Equipments Co", Date: "06 Jul 2026", Items: "4", Total: "Rs. 1,24,000", Status: "Ordered" },
  ]},
  Accounts: { description: "Track receipts, expenses, outstanding invoices and cash flow.", addLabel: "Record Transaction", columns: ["Transaction ID", "Type", "Party", "Date", "Amount", "Mode"], rows: [
    { "Transaction ID": "TXN-260710-44", Type: "Receipt", Party: "AquaPure Systems", Date: "10 Jul 2026", Amount: "Rs. 24,780", Mode: "Bank" },
    { "Transaction ID": "TXN-260710-43", Type: "Expense", Party: "LabChem India", Date: "10 Jul 2026", Amount: "Rs. 12,400", Mode: "UPI" },
  ]},
};

function ModuleScreen({ module, query, notify }: { module: ModuleKey; query: string; notify: (message: string) => void }) {
  const config = module === "Reports" || module === "Settings" ? null : moduleConfig[module];
  const [rows, setRows] = useState<ModuleRow[]>(config?.rows ?? []);
  const [showForm, setShowForm] = useState(false);
  const [draft, setDraft] = useState<ModuleRow>({});

  if (module === "Reports") return <ReportsScreen notify={notify} />;
  if (module === "Settings") return <SettingsScreen notify={notify} />;
  if (!config) return null;

  const filtered = rows.filter(row => Object.values(row).join(" ").toLowerCase().includes(query.toLowerCase()));
  const save = () => {
    if (!Object.values(draft).some(Boolean)) return notify("At least one field fill pannunga");
    setRows([{ ...Object.fromEntries(config.columns.map(c => [c, draft[c] || "—"])) }, ...rows]);
    setDraft({}); setShowForm(false); notify(`${config.addLabel} saved successfully`);
  };
  const exportCsv = () => {
    const csv = [config.columns.join(","), ...rows.map(r => config.columns.map(c => `"${r[c] || ""}"`).join(","))].join("\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    const a = document.createElement("a"); a.href = url; a.download = `${module.toLowerCase()}-export.csv`; a.click(); URL.revokeObjectURL(url);
    notify(`${module} Excel export ready`);
  };

  return <section className="module-screen">
    <div className="module-toolbar"><div><h2>{module} Management</h2><p>{config.description}</p></div><div><button className="secondary" onClick={exportCsv}>Export Excel</button><button className="primary" onClick={() => setShowForm(!showForm)}>+ {config.addLabel}</button></div></div>
    {showForm && <div className="entry-form"><div className="form-title"><b>{config.addLabel}</b><button onClick={() => setShowForm(false)}>×</button></div><div className="form-grid">{config.columns.map(col => <label key={col}><span>{col}</span><input value={draft[col] || ""} onChange={e => setDraft({ ...draft, [col]: e.target.value })} placeholder={`Enter ${col.toLowerCase()}`} /></label>)}</div><div className="form-actions"><button className="secondary" onClick={() => setShowForm(false)}>Cancel</button><button className="primary" onClick={save}>Save Record</button></div></div>}
    <div className="module-summary"><article><span>Total records</span><b>{rows.length}</b></article><article><span>Active this month</span><b>{Math.max(rows.length - 1, 1)}</b></article><article><span>Needs attention</span><b>1</b></article></div>
    <div className="panel module-table"><div className="panel-head"><div><h2>All {module}</h2><p>{filtered.length} records found</p></div></div><div className="table-wrap"><table><thead><tr>{config.columns.map(c => <th key={c}>{c}</th>)}<th>Action</th></tr></thead><tbody>{filtered.map((row, i) => <tr key={i}>{config.columns.map((c, ci) => <td key={c}>{ci === 0 ? <b>{row[c]}</b> : c === "Status" ? <span className={`badge ${row[c]?.toLowerCase().replace(" ", "-")}`}>{row[c]}</span> : row[c]}</td>)}<td><button className="row-action" onClick={() => notify(`${module} record opened`)}>View</button></td></tr>)}</tbody></table>{filtered.length === 0 && <div className="empty">No matching records found</div>}</div></div>
  </section>;
}

function ReportsScreen({ notify }: { notify: (message: string) => void }) {
  const reports = [["GST Sales Report", "Invoice, tax and payment summary"], ["Sample Status Report", "Registered to delivered sample tracking"], ["Inventory Valuation", "Current stock quantity and value"], ["Outstanding Report", "Customer-wise pending payments"], ["Purchase Register", "Supplier purchases and input GST"], ["Lab Performance", "Turnaround time and technician output"]];
  return <section className="module-screen"><div className="module-toolbar"><div><h2>Business Reports</h2><p>Generate, preview and export operational reports.</p></div><button className="secondary" onClick={() => notify("Report schedule saved")}>Schedule Reports</button></div><div className="report-grid">{reports.map(([title, desc], i) => <article className="panel report-card" key={title}><Icon>{["₹","⌬","◫","◎","⇄","▥"][i]}</Icon><div><h3>{title}</h3><p>{desc}</p></div><select aria-label={`${title} period`}><option>This month</option><option>Last month</option><option>Financial year</option></select><button className="primary" onClick={() => notify(`${title} generated`)}>Generate PDF</button></article>)}</div></section>;
}

function SettingsScreen({ notify }: { notify: (message: string) => void }) {
  const [company, setCompany] = useState("VY Research Centre");
  const [gst, setGst] = useState("33ABCDE1234F1Z5");
  return <section className="module-screen"><div className="module-toolbar"><div><h2>Company Settings</h2><p>Branding, GST, invoice and laboratory preferences.</p></div></div><div className="panel settings-card"><div className="form-grid"><label><span>Company name</span><input value={company} onChange={e => setCompany(e.target.value)} /></label><label><span>GSTIN</span><input value={gst} onChange={e => setGst(e.target.value)} /></label><label><span>Invoice prefix</span><input defaultValue="INV-2026" /></label><label><span>Sample prefix</span><input defaultValue="SMP" /></label><label><span>Default GST rate</span><select><option>18%</option><option>12%</option><option>5%</option></select></label><label><span>Print format</span><select><option>A4 Invoice</option><option>Thermal 80mm</option></select></label></div><div className="form-actions"><button className="primary" onClick={() => notify("Company settings saved")}>Save Settings</button></div></div></section>;
}

function Icon({ children }: { children: React.ReactNode }) {
  return <span className="icon">{children}</span>;
}

export function LabCoreApp() {
  const [active, setActive] = useState<"Overview" | ModuleKey>("Overview");
  const [period, setPeriod] = useState("Today");
  const [query, setQuery] = useState("");
  const [toast, setToast] = useState("");
  const [menu, setMenu] = useState(false);

  const visibleSamples = useMemo(() => samples.filter((s) =>
    `${s.id} ${s.customer} ${s.type} ${s.status}`.toLowerCase().includes(query.toLowerCase())
  ), [query]);

  function notify(message: string) {
    setToast(message);
    window.setTimeout(() => setToast(""), 2400);
  }

  return (
    <main className="app-shell">
      <aside className={menu ? "sidebar open" : "sidebar"}>
        <div className="brand">
          <div className="brand-mark">L<span>+</span></div>
          <div><strong>LabCore</strong><small>ERP + LIMS</small></div>
          <button className="mobile-close" onClick={() => setMenu(false)}>×</button>
        </div>
        <div className="workspace"><small>WORKSPACE</small><b>VY Research Centre</b><span>Single company • Private</span></div>
        <nav>
          {nav.map(([label, glyph]) => <button key={label} className={active === label ? "active" : ""} onClick={() => { setActive(label); setMenu(false); }}><Icon>{glyph}</Icon>{label}{label === "Laboratory" && <em>8</em>}</button>)}
        </nav>
        <div className="sidebar-foot">
          <button className={active === "Settings" ? "active" : ""} onClick={() => setActive("Settings")}><Icon>⚙</Icon>Settings</button>
          <div className="user"><span>KA</span><div><b>Kathir Admin</b><small>Administrator</small></div><button aria-label="More account options">⋮</button></div>
        </div>
      </aside>

      <section className="content">
        <header className="topbar">
          <button className="menu-button" onClick={() => setMenu(true)}>☰</button>
          <div className="search"><span>⌕</span><input aria-label="Search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search sample, invoice, customer..."/><kbd>⌘ K</kbd></div>
          <button className="round" aria-label="Notifications">♢<i /></button>
          <button className="help">? <span>Help</span></button>
        </header>

        <div className="page">
          <div className="heading-row">
            <div><p className="eyebrow">FRIDAY, 10 JULY 2026</p><h1>{active}</h1><p>{active === "Overview" ? "Good afternoon, Kathir. Here’s what’s happening in your lab today." : "Manage your company records and daily operations from this workspace."}</p></div>
            <div className="actions"><button className="secondary" onClick={() => setActive("Billing")}>＋ New Invoice</button><button className="primary" onClick={() => setActive("Laboratory")}>＋ Register Sample</button></div>
          </div>

          {active === "Overview" ? <>
          <div className="filter-row"><div className="periods">{["Today", "This week", "This month"].map(p => <button key={p} onClick={() => setPeriod(p)} className={period === p ? "selected" : ""}>{p}</button>)}</div><button className="date">▣ &nbsp; 10 Jul 2026</button></div>

          <section className="stats">
            <article><div className="stat-top"><Icon>⌬</Icon><span className="up">↗ 12.5%</span></div><p>Samples received</p><strong>{period === "Today" ? "24" : period === "This week" ? "146" : "618"}</strong><small>8 awaiting assignment</small></article>
            <article><div className="stat-top"><Icon>◷</Icon><span className="neutral">— 0%</span></div><p>Tests in progress</p><strong>18</strong><small>6 due today</small></article>
            <article><div className="stat-top"><Icon>✓</Icon><span className="up">↗ 8.2%</span></div><p>Reports completed</p><strong>12</strong><small>4 pending approval</small></article>
            <article className="revenue"><div className="stat-top"><Icon>₹</Icon><span className="up">↗ 18.4%</span></div><p>Revenue</p><strong>₹1,28,450</strong><small>₹32,600 outstanding</small></article>
          </section>

          <section className="main-grid">
            <article className="panel samples-panel">
              <div className="panel-head"><div><h2>Sample tracking</h2><p>Live status of recent laboratory samples</p></div><button onClick={() => setActive("Laboratory")}>View all <span>→</span></button></div>
              <div className="table-wrap"><table><thead><tr><th>Sample ID</th><th>Customer</th><th>Test</th><th>Status</th><th>Due</th><th>Tech</th></tr></thead><tbody>
                {visibleSamples.map((s) => <tr key={s.id}><td><b>{s.id}</b><small>{s.type} sample</small></td><td>{s.customer}</td><td>{s.test}</td><td><span className={`badge ${s.status.toLowerCase()}`}>● {s.status}</span></td><td className={s.due === "Today" ? "due" : ""}>{s.due}</td><td><span className="avatar">{s.initials}</span></td></tr>)}
              </tbody></table>{visibleSamples.length === 0 && <div className="empty">No records match “{query}”</div>}</div>
            </article>

            <article className="panel quick"><div className="panel-head"><div><h2>Quick actions</h2><p>Commonly used tasks</p></div></div><div className="quick-grid">
              {[ ["⌬","Register sample","Create a new sample entry","Laboratory"], ["▣","Create invoice","GST or proforma invoice","Billing"], ["✎","Enter results","Update test observations","Laboratory"], ["⇩","Import from Excel","Customers, products or stock","Inventory"] ].map(([i,t,d,target]) => <button key={t} onClick={() => setActive(target as ModuleKey)}><Icon>{i}</Icon><span><b>{t}</b><small>{d}</small></span><em>›</em></button>)}
            </div></article>
          </section>

          <section className="lower-grid">
            <article className="panel revenue-chart"><div className="panel-head"><div><h2>Revenue overview</h2><p>Invoices raised vs payments received</p></div><select aria-label="Revenue period"><option>Last 7 days</option><option>Last 30 days</option></select></div><div className="legend"><span><i className="navy"/>Invoiced ₹2.84L</span><span><i className="orange"/>Received ₹2.31L</span></div><div className="chart"><div className="y-labels"><span>60K</span><span>40K</span><span>20K</span><span>0</span></div><div className="bars">{[[42,34],[57,46],[35,30],[51,38],[44,43],[62,52],[48,39]].map((v,i)=><div className="bar-day" key={i}><div className="bar-pair"><i style={{height:`${v[0]}%`}}/><i style={{height:`${v[1]}%`}}/></div><span>{["Sat","Sun","Mon","Tue","Wed","Thu","Fri"][i]}</span></div>)}</div></div></article>
            <article className="panel low-stock"><div className="panel-head"><div><h2>Low stock alerts</h2><p>Items below reorder level</p></div><button onClick={() => setActive("Inventory")}>View inventory →</button></div>{inventory.map(item=><div className="stock" key={item.sku}><div className="stock-icon">◇</div><div><b>{item.name}</b><small>{item.sku} • {item.stock} remaining</small><div className="progress"><i style={{width:`${item.level}%`}}/></div></div><button onClick={()=>notify(`Reorder created for ${item.name}`)}>Reorder</button></div>)}</article>
          </section></> : <ModuleScreen key={active} module={active} query={query} notify={notify} />}
        </div>
      </section>
      {toast && <div className="toast">✓ {toast}</div>}
    </main>
  );
}
