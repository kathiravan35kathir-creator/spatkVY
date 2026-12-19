import { a as require_react, o as __toESM, t as require_jsx_runtime } from "../index.js";
//#region app/labcore-app.tsx
var import_react = /* @__PURE__ */ __toESM(require_react(), 1);
var import_jsx_runtime = require_jsx_runtime();
var nav = [
	["Overview", "⌂"],
	["Laboratory", "⌬"],
	["Billing", "▣"],
	["Inventory", "◫"],
	["Customers", "◎"],
	["Purchases", "⇄"],
	["Accounts", "₹"],
	["Reports", "▥"]
];
var samples = [
	{
		id: "SMP-260710-018",
		customer: "Greenfield Organics",
		type: "Soil",
		test: "NPK Analysis",
		status: "Testing",
		due: "Today",
		initials: "AK"
	},
	{
		id: "SMP-260710-017",
		customer: "AquaPure Systems",
		type: "Water",
		test: "Drinking Water Panel",
		status: "Verification",
		due: "Today",
		initials: "RS"
	},
	{
		id: "SMP-260709-052",
		customer: "Harvest Foods Pvt Ltd",
		type: "Food",
		test: "Nutrition Analysis",
		status: "Registered",
		due: "12 Jul",
		initials: "—"
	},
	{
		id: "SMP-260709-049",
		customer: "Sri Ganesh Chemicals",
		type: "Chemical",
		test: "Purity & Composition",
		status: "Approved",
		due: "Completed",
		initials: "VM"
	}
];
var inventory = [
	{
		name: "Sulphuric Acid 98%",
		sku: "CHM-0041",
		stock: "3.5 L",
		level: 18
	},
	{
		name: "Whatman Filter Paper",
		sku: "CON-0128",
		stock: "2 boxes",
		level: 22
	},
	{
		name: "pH Buffer Solution 7.0",
		sku: "CHM-0082",
		stock: "4 bottles",
		level: 31
	}
];
function Icon({ children }) {
	return /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
		className: "icon",
		children
	});
}
function LabCoreApp() {
	const [active, setActive] = (0, import_react.useState)("Overview");
	const [period, setPeriod] = (0, import_react.useState)("Today");
	const [query, setQuery] = (0, import_react.useState)("");
	const [toast, setToast] = (0, import_react.useState)("");
	const [menu, setMenu] = (0, import_react.useState)(false);
	const visibleSamples = (0, import_react.useMemo)(() => samples.filter((s) => `${s.id} ${s.customer} ${s.type} ${s.status}`.toLowerCase().includes(query.toLowerCase())), [query]);
	function notify(message) {
		setToast(message);
		window.setTimeout(() => setToast(""), 2400);
	}
	return /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("main", {
		className: "app-shell",
		children: [
			/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("aside", {
				className: menu ? "sidebar open" : "sidebar",
				children: [
					/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
						className: "brand",
						children: [
							/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
								className: "brand-mark",
								children: ["L", /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: "+" })]
							}),
							/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("strong", { children: "LabCore" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("small", { children: "ERP + LIMS" })] }),
							/* @__PURE__ */ (0, import_jsx_runtime.jsx)("button", {
								className: "mobile-close",
								onClick: () => setMenu(false),
								children: "×"
							})
						]
					}),
					/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
						className: "workspace",
						children: [
							/* @__PURE__ */ (0, import_jsx_runtime.jsx)("small", { children: "WORKSPACE" }),
							/* @__PURE__ */ (0, import_jsx_runtime.jsx)("b", { children: "VY Research Centre" }),
							/* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: "Single company • Private" })
						]
					}),
					/* @__PURE__ */ (0, import_jsx_runtime.jsx)("nav", { children: nav.map(([label, glyph]) => /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("button", {
						className: active === label ? "active" : "",
						onClick: () => {
							setActive(label);
							setMenu(false);
						},
						children: [
							/* @__PURE__ */ (0, import_jsx_runtime.jsx)(Icon, { children: glyph }),
							label,
							label === "Laboratory" && /* @__PURE__ */ (0, import_jsx_runtime.jsx)("em", { children: "8" })
						]
					}, label)) }),
					/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
						className: "sidebar-foot",
						children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("button", {
							onClick: () => notify("Settings opened"),
							children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(Icon, { children: "⚙" }), "Settings"]
						}), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
							className: "user",
							children: [
								/* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: "KA" }),
								/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("b", { children: "Kathir Admin" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("small", { children: "Administrator" })] }),
								/* @__PURE__ */ (0, import_jsx_runtime.jsx)("button", {
									"aria-label": "More account options",
									children: "⋮"
								})
							]
						})]
					})
				]
			}),
			/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("section", {
				className: "content",
				children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("header", {
					className: "topbar",
					children: [
						/* @__PURE__ */ (0, import_jsx_runtime.jsx)("button", {
							className: "menu-button",
							onClick: () => setMenu(true),
							children: "☰"
						}),
						/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
							className: "search",
							children: [
								/* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: "⌕" }),
								/* @__PURE__ */ (0, import_jsx_runtime.jsx)("input", {
									"aria-label": "Search",
									value: query,
									onChange: (e) => setQuery(e.target.value),
									placeholder: "Search sample, invoice, customer..."
								}),
								/* @__PURE__ */ (0, import_jsx_runtime.jsx)("kbd", { children: "⌘ K" })
							]
						}),
						/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("button", {
							className: "round",
							"aria-label": "Notifications",
							children: ["♢", /* @__PURE__ */ (0, import_jsx_runtime.jsx)("i", {})]
						}),
						/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("button", {
							className: "help",
							children: ["? ", /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: "Help" })]
						})
					]
				}), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
					className: "page",
					children: [
						/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
							className: "heading-row",
							children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", { children: [
								/* @__PURE__ */ (0, import_jsx_runtime.jsx)("p", {
									className: "eyebrow",
									children: "FRIDAY, 10 JULY 2026"
								}),
								/* @__PURE__ */ (0, import_jsx_runtime.jsx)("h1", { children: active }),
								/* @__PURE__ */ (0, import_jsx_runtime.jsx)("p", { children: "Good afternoon, Kathir. Here’s what’s happening in your lab today." })
							] }), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
								className: "actions",
								children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("button", {
									className: "secondary",
									onClick: () => notify("Invoice draft created"),
									children: "＋ New Invoice"
								}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("button", {
									className: "primary",
									onClick: () => notify("Sample registration opened"),
									children: "＋ Register Sample"
								})]
							})]
						}),
						/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
							className: "filter-row",
							children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("div", {
								className: "periods",
								children: [
									"Today",
									"This week",
									"This month"
								].map((p) => /* @__PURE__ */ (0, import_jsx_runtime.jsx)("button", {
									onClick: () => setPeriod(p),
									className: period === p ? "selected" : "",
									children: p
								}, p))
							}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("button", {
								className: "date",
								children: "▣ \xA0 10 Jul 2026"
							})]
						}),
						/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("section", {
							className: "stats",
							children: [
								/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("article", { children: [
									/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
										className: "stat-top",
										children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(Icon, { children: "⌬" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
											className: "up",
											children: "↗ 12.5%"
										})]
									}),
									/* @__PURE__ */ (0, import_jsx_runtime.jsx)("p", { children: "Samples received" }),
									/* @__PURE__ */ (0, import_jsx_runtime.jsx)("strong", { children: period === "Today" ? "24" : period === "This week" ? "146" : "618" }),
									/* @__PURE__ */ (0, import_jsx_runtime.jsx)("small", { children: "8 awaiting assignment" })
								] }),
								/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("article", { children: [
									/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
										className: "stat-top",
										children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(Icon, { children: "◷" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
											className: "neutral",
											children: "— 0%"
										})]
									}),
									/* @__PURE__ */ (0, import_jsx_runtime.jsx)("p", { children: "Tests in progress" }),
									/* @__PURE__ */ (0, import_jsx_runtime.jsx)("strong", { children: "18" }),
									/* @__PURE__ */ (0, import_jsx_runtime.jsx)("small", { children: "6 due today" })
								] }),
								/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("article", { children: [
									/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
										className: "stat-top",
										children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(Icon, { children: "✓" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
											className: "up",
											children: "↗ 8.2%"
										})]
									}),
									/* @__PURE__ */ (0, import_jsx_runtime.jsx)("p", { children: "Reports completed" }),
									/* @__PURE__ */ (0, import_jsx_runtime.jsx)("strong", { children: "12" }),
									/* @__PURE__ */ (0, import_jsx_runtime.jsx)("small", { children: "4 pending approval" })
								] }),
								/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("article", {
									className: "revenue",
									children: [
										/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
											className: "stat-top",
											children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)(Icon, { children: "₹" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
												className: "up",
												children: "↗ 18.4%"
											})]
										}),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("p", { children: "Revenue" }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("strong", { children: "₹1,28,450" }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("small", { children: "₹32,600 outstanding" })
									]
								})
							]
						}),
						/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("section", {
							className: "main-grid",
							children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("article", {
								className: "panel samples-panel",
								children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
									className: "panel-head",
									children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("h2", { children: "Sample tracking" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("p", { children: "Live status of recent laboratory samples" })] }), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("button", {
										onClick: () => setActive("Laboratory"),
										children: ["View all ", /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: "→" })]
									})]
								}), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
									className: "table-wrap",
									children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("table", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("thead", { children: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("tr", { children: [
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("th", { children: "Sample ID" }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("th", { children: "Customer" }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("th", { children: "Test" }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("th", { children: "Status" }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("th", { children: "Due" }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("th", { children: "Tech" })
									] }) }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("tbody", { children: visibleSamples.map((s) => /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("tr", { children: [
										/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("td", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("b", { children: s.id }), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("small", { children: [s.type, " sample"] })] }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("td", { children: s.customer }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("td", { children: s.test }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("td", { children: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("span", {
											className: `badge ${s.status.toLowerCase()}`,
											children: ["● ", s.status]
										}) }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("td", {
											className: s.due === "Today" ? "due" : "",
											children: s.due
										}),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("td", { children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", {
											className: "avatar",
											children: s.initials
										}) })
									] }, s.id)) })] }), visibleSamples.length === 0 && /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
										className: "empty",
										children: [
											"No records match “",
											query,
											"”"
										]
									})]
								})]
							}), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("article", {
								className: "panel quick",
								children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("div", {
									className: "panel-head",
									children: /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("h2", { children: "Quick actions" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("p", { children: "Commonly used tasks" })] })
								}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("div", {
									className: "quick-grid",
									children: [
										[
											"⌬",
											"Register sample",
											"Create a new sample entry"
										],
										[
											"▣",
											"Create invoice",
											"GST or proforma invoice"
										],
										[
											"✎",
											"Enter results",
											"Update test observations"
										],
										[
											"⇩",
											"Import from Excel",
											"Customers, products or stock"
										]
									].map(([i, t, d]) => /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("button", {
										onClick: () => notify(`${t} opened`),
										children: [
											/* @__PURE__ */ (0, import_jsx_runtime.jsx)(Icon, { children: i }),
											/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("span", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("b", { children: t }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("small", { children: d })] }),
											/* @__PURE__ */ (0, import_jsx_runtime.jsx)("em", { children: "›" })
										]
									}, t))
								})]
							})]
						}),
						/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("section", {
							className: "lower-grid",
							children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("article", {
								className: "panel revenue-chart",
								children: [
									/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
										className: "panel-head",
										children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("h2", { children: "Revenue overview" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("p", { children: "Invoices raised vs payments received" })] }), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("select", {
											"aria-label": "Revenue period",
											children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("option", { children: "Last 7 days" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("option", { children: "Last 30 days" })]
										})]
									}),
									/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
										className: "legend",
										children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("span", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("i", { className: "navy" }), "Invoiced ₹2.84L"] }), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("span", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("i", { className: "orange" }), "Received ₹2.31L"] })]
									}),
									/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
										className: "chart",
										children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
											className: "y-labels",
											children: [
												/* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: "60K" }),
												/* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: "40K" }),
												/* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: "20K" }),
												/* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: "0" })
											]
										}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("div", {
											className: "bars",
											children: [
												[42, 34],
												[57, 46],
												[35, 30],
												[51, 38],
												[44, 43],
												[62, 52],
												[48, 39]
											].map((v, i) => /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
												className: "bar-day",
												children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
													className: "bar-pair",
													children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("i", { style: { height: `${v[0]}%` } }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("i", { style: { height: `${v[1]}%` } })]
												}), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("span", { children: [
													"Sat",
													"Sun",
													"Mon",
													"Tue",
													"Wed",
													"Thu",
													"Fri"
												][i] })]
											}, i))
										})]
									})
								]
							}), /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("article", {
								className: "panel low-stock",
								children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
									className: "panel-head",
									children: [/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", { children: [/* @__PURE__ */ (0, import_jsx_runtime.jsx)("h2", { children: "Low stock alerts" }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("p", { children: "Items below reorder level" })] }), /* @__PURE__ */ (0, import_jsx_runtime.jsx)("button", {
										onClick: () => setActive("Inventory"),
										children: "View inventory →"
									})]
								}), inventory.map((item) => /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
									className: "stock",
									children: [
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("div", {
											className: "stock-icon",
											children: "◇"
										}),
										/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", { children: [
											/* @__PURE__ */ (0, import_jsx_runtime.jsx)("b", { children: item.name }),
											/* @__PURE__ */ (0, import_jsx_runtime.jsxs)("small", { children: [
												item.sku,
												" • ",
												item.stock,
												" remaining"
											] }),
											/* @__PURE__ */ (0, import_jsx_runtime.jsx)("div", {
												className: "progress",
												children: /* @__PURE__ */ (0, import_jsx_runtime.jsx)("i", { style: { width: `${item.level}%` } })
											})
										] }),
										/* @__PURE__ */ (0, import_jsx_runtime.jsx)("button", {
											onClick: () => notify(`Reorder created for ${item.name}`),
											children: "Reorder"
										})
									]
								}, item.sku))]
							})]
						})
					]
				})]
			}),
			toast && /* @__PURE__ */ (0, import_jsx_runtime.jsxs)("div", {
				className: "toast",
				children: ["✓ ", toast]
			})
		]
	});
}
//#endregion
export { LabCoreApp };
