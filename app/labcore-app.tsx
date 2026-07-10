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

function Icon({ children }: { children: React.ReactNode }) {
  return <span className="icon">{children}</span>;
}

export function LabCoreApp() {
  const [active, setActive] = useState("Overview");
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
          <button onClick={() => notify("Settings opened")}><Icon>⚙</Icon>Settings</button>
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
            <div><p className="eyebrow">FRIDAY, 10 JULY 2026</p><h1>{active}</h1><p>Good afternoon, Kathir. Here’s what’s happening in your lab today.</p></div>
            <div className="actions"><button className="secondary" onClick={() => notify("Invoice draft created")}>＋ New Invoice</button><button className="primary" onClick={() => notify("Sample registration opened")}>＋ Register Sample</button></div>
          </div>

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
              {[ ["⌬","Register sample","Create a new sample entry"], ["▣","Create invoice","GST or proforma invoice"], ["✎","Enter results","Update test observations"], ["⇩","Import from Excel","Customers, products or stock"] ].map(([i,t,d]) => <button key={t} onClick={() => notify(`${t} opened`)}><Icon>{i}</Icon><span><b>{t}</b><small>{d}</small></span><em>›</em></button>)}
            </div></article>
          </section>

          <section className="lower-grid">
            <article className="panel revenue-chart"><div className="panel-head"><div><h2>Revenue overview</h2><p>Invoices raised vs payments received</p></div><select aria-label="Revenue period"><option>Last 7 days</option><option>Last 30 days</option></select></div><div className="legend"><span><i className="navy"/>Invoiced ₹2.84L</span><span><i className="orange"/>Received ₹2.31L</span></div><div className="chart"><div className="y-labels"><span>60K</span><span>40K</span><span>20K</span><span>0</span></div><div className="bars">{[[42,34],[57,46],[35,30],[51,38],[44,43],[62,52],[48,39]].map((v,i)=><div className="bar-day" key={i}><div className="bar-pair"><i style={{height:`${v[0]}%`}}/><i style={{height:`${v[1]}%`}}/></div><span>{["Sat","Sun","Mon","Tue","Wed","Thu","Fri"][i]}</span></div>)}</div></div></article>
            <article className="panel low-stock"><div className="panel-head"><div><h2>Low stock alerts</h2><p>Items below reorder level</p></div><button onClick={() => setActive("Inventory")}>View inventory →</button></div>{inventory.map(item=><div className="stock" key={item.sku}><div className="stock-icon">◇</div><div><b>{item.name}</b><small>{item.sku} • {item.stock} remaining</small><div className="progress"><i style={{width:`${item.level}%`}}/></div></div><button onClick={()=>notify(`Reorder created for ${item.name}`)}>Reorder</button></div>)}</article>
          </section>
        </div>
      </section>
      {toast && <div className="toast">✓ {toast}</div>}
    </main>
  );
}
