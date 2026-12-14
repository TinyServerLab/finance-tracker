import React, { useEffect, useState } from "react";
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
  ReferenceLine, ScatterChart, Scatter, ZAxis,
} from "recharts";
import { api } from "../api/client.js";
import ScanReceiptButton from "../components/ScanReceiptButton.jsx";

// Categorical slots in fixed order (validated for colour-blind separation);
// a store keeps its colour by its position in the store list, never its rank.
const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"];
const OTHER = "#94a3b8";
const fmt = (v) => Number(v || 0).toFixed(2);

function Change({ value, suffix = "%" }) {
  if (value === null || value === undefined) return <span className="text-slate-400">—</span>;
  const n = Number(value);
  // Arrow + sign carry the direction, so it isn't conveyed by colour alone.
  const tone = n > 0 ? "text-rose-600" : n < 0 ? "text-emerald-600" : "text-slate-500";
  return <span className={tone}>{n > 0 ? "▲ +" : n < 0 ? "▼ " : ""}{n.toFixed(1)}{suffix}</span>;
}

export default function Inflation() {
  const [months, setMonths] = useState(12);
  const [summary, setSummary] = useState(null);
  const [stores, setStores] = useState(null);
  const [cpi, setCpi] = useState([]);
  const [selected, setSelected] = useState(null);
  const [history, setHistory] = useState(null);
  const [cpiForm, setCpiForm] = useState({ month: new Date().toISOString().slice(0, 7), value: "" });
  const [error, setError] = useState("");

  async function load() {
    const [s, st, c] = await Promise.all([
      api.get(`/inflation/summary?months=${months}`),
      api.get(`/inflation/stores?months=${Math.min(months, 12)}`),
      api.get("/inflation/cpi"),
    ]);
    setSummary(s);
    setStores(st);
    setCpi(c);
  }
  useEffect(() => { load().catch((e) => setError(e.message)); }, [months]);

  useEffect(() => {
    if (!selected) return setHistory(null);
    api.get(`/inflation/items/${selected}?months=${Math.max(months, 24)}`).then(setHistory).catch((e) => setError(e.message));
  }, [selected, months]);

  async function run(fn) {
    setError("");
    try {
      await fn();
      await load();
    } catch (err) {
      setError(err.message);
    }
  }

  const saveCpi = (e) => {
    e.preventDefault();
    run(async () => {
      await api.put("/inflation/cpi", { month: cpiForm.month, value: Number(cpiForm.value) });
      setCpiForm({ ...cpiForm, value: "" });
    });
  };

  const index = summary?.index.map((p) => ({
    month: p.month,
    personal: p.personal === null ? null : Number(p.personal),
    cpi: p.cpi === null ? null : Number(p.cpi),
  })) || [];
  const hasIndex = index.some((p) => p.personal !== null);
  const hasCpi = index.some((p) => p.cpi !== null);
  const riser = summary?.items.find((i) => Number(i.change_pct) > 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h2 className="text-xl font-semibold">Inflation</h2>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <label className="text-slate-500" htmlFor="window">Last</label>
          <select id="window" value={months} onChange={(e) => setMonths(Number(e.target.value))} className="border border-slate-300 rounded px-2 py-1">
            {[6, 12, 24, 36].map((m) => <option key={m} value={m}>{m} months</option>)}
          </select>
          <ScanReceiptButton onError={setError} />
        </div>
      </div>

      {error && <div className="text-sm text-red-700 bg-red-50 border border-red-200 rounded px-3 py-2">{error}</div>}

      {summary && summary.items.length === 0 && (
        <div className="bg-white rounded-lg shadow p-6 text-sm text-slate-500 text-center">
          Scan shopping receipts to start tracking what you pay for each item. Prices show up here after your first receipt;
          inflation rates need about 3 months of history.
        </div>
      )}

      {summary && summary.items.length > 0 && (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <Tile label="Your inflation" hint="Per year, from your own receipts"
              value={summary.personal_rate === null ? "—" : <Change value={summary.personal_rate} />}
              empty={summary.personal_rate === null && "Needs ~3 months of repeat purchases"} />
            <Tile label="Official CPI" hint="Year on year"
              value={summary.cpi_yoy === null ? "—" : <Change value={summary.cpi_yoy} />}
              empty={summary.cpi_yoy === null && "Add CPI for the same month last year below"} />
            <Tile label="Items tracked" value={summary.items.length} hint={`${summary.items.filter((i) => i.change_pct !== null).length} with a price change to compare`} />
            <Tile label="Biggest riser" value={riser ? <Change value={riser.change_pct} /> : "—"} hint={riser ? `${riser.name}, per ${riser.unit}` : "No price rises yet"} />
          </div>

          <Section title="Your basket vs. official CPI" subtitle="100 = prices at the start of the period. Your basket weights each item by what you spend on it.">
            {!hasIndex ? (
              <p className="text-sm text-slate-400 py-8 text-center">Buy the same items in two different months to see your basket move.</p>
            ) : (
              <>
                <ResponsiveContainer width="100%" height={260}>
                  <LineChart data={index}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} domain={["auto", "auto"]} />
                    <ReferenceLine y={100} stroke="#94a3b8" />
                    <Tooltip formatter={(v) => Number(v).toFixed(1)} />
                    <Legend />
                    <Line type="monotone" dataKey="personal" name="Your basket" stroke={SERIES[0]} strokeWidth={2} dot={false} connectNulls />
                    {hasCpi && <Line type="monotone" dataKey="cpi" name="Official CPI" stroke={SERIES[1]} strokeWidth={2} dot={false} connectNulls />}
                  </LineChart>
                </ResponsiveContainer>
                <details className="mt-2 text-xs">
                  <summary className="cursor-pointer text-slate-500">Show as table</summary>
                  <table className="mt-2 text-sm">
                    <thead><tr className="text-left text-slate-500"><th className="pr-6">Month</th><th className="pr-6 text-right">Your basket</th><th className="text-right">CPI</th></tr></thead>
                    <tbody>
                      {index.map((p) => (
                        <tr key={p.month}><td className="pr-6">{p.month}</td><td className="pr-6 text-right">{p.personal?.toFixed(1) ?? "—"}</td><td className="text-right">{p.cpi?.toFixed(1) ?? "—"}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </details>
              </>
            )}
          </Section>

          <Section title="By group" subtitle="Each group's own basket, largest spend first.">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-slate-500 border-b">
                  <th className="px-3 py-2">Group</th>
                  <th className="px-3 py-2 text-right">Items</th>
                  <th className="px-3 py-2 text-right">Spent</th>
                  <th className="px-3 py-2 text-right">Change</th>
                  <th className="px-3 py-2 text-right">Per year</th>
                </tr>
              </thead>
              <tbody>
                {summary.groups.map((g) => (
                  <tr key={g.product_group} className="border-b last:border-0">
                    <td className="px-3 py-2">{g.product_group}</td>
                    <td className="px-3 py-2 text-right">{g.items}</td>
                    <td className="px-3 py-2 text-right">{fmt(g.spend)}</td>
                    <td className="px-3 py-2 text-right"><Change value={g.change_pct} /></td>
                    <td className="px-3 py-2 text-right"><Change value={g.annualised_pct} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>

          <Section title="Item prices" subtitle="Monthly median price per kg, litre or piece, so smaller packs at the same price count as a rise. Select an item for its full history.">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-slate-500 border-b">
                    <th className="px-3 py-2">Item</th>
                    <th className="px-3 py-2">Trend</th>
                    <th className="px-3 py-2 text-right">First</th>
                    <th className="px-3 py-2 text-right">Latest</th>
                    <th className="px-3 py-2 text-right">Change</th>
                    <th className="px-3 py-2 text-right">Per year</th>
                    <th className="px-3 py-2 text-right">Bought</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.items.map((i) => (
                    <tr key={i.product_id} className={`border-b last:border-0 hover:bg-slate-50 ${selected === i.product_id ? "bg-slate-50" : ""}`}>
                      <td className="px-3 py-2">
                        <button onClick={() => setSelected(selected === i.product_id ? null : i.product_id)} className="text-left hover:underline">
                          {i.name}
                        </button>
                        <span className="block text-xs text-slate-400">{i.product_group}</span>
                      </td>
                      <td className="px-3 py-2">
                        {i.monthly.length > 1 ? (
                          <LineChart width={96} height={28} data={i.monthly.map((p) => ({ price: Number(p.price) }))}>
                            <YAxis hide domain={["auto", "auto"]} />
                            <Line dataKey="price" stroke={SERIES[0]} strokeWidth={2} dot={false} isAnimationActive={false} />
                          </LineChart>
                        ) : <span className="text-xs text-slate-300">one month</span>}
                      </td>
                      <td className="px-3 py-2 text-right whitespace-nowrap">{fmt(i.first_price)}<span className="text-xs text-slate-400"> /{i.unit}</span></td>
                      <td className="px-3 py-2 text-right whitespace-nowrap">{fmt(i.latest_price)}<span className="text-xs text-slate-400"> /{i.unit}</span></td>
                      <td className="px-3 py-2 text-right"><Change value={i.change_pct} /></td>
                      <td className="px-3 py-2 text-right"><Change value={i.annualised_pct} /></td>
                      <td className="px-3 py-2 text-right">{i.purchases}×</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {history && <ItemHistory history={history} onClose={() => setSelected(null)} />}
          </Section>

          {summary.shrinkflation.length > 0 && (
            <Section title="Shrinkflation" subtitle="Same or higher pack price, less in the pack.">
              <div className="divide-y">
                {summary.shrinkflation.map((s) => (
                  <div key={s.product_id} className="flex flex-wrap justify-between gap-2 py-2 text-sm">
                    <span className="font-medium">{s.name}</span>
                    <span className="text-slate-600">
                      {Number(s.first_pack)} {s.base_unit} for {fmt(s.first_pack_price)} ({s.first_date}) → {Number(s.last_pack)} {s.base_unit} for {fmt(s.last_pack_price)} ({s.last_date})
                    </span>
                  </div>
                ))}
              </div>
            </Section>
          )}

          {stores && (
            <Section title="Where it's cheapest" subtitle="Items you bought at two or more stores, by median price per unit (last 12 months at most).">
              {stores.items.length === 0 ? (
                <p className="text-sm text-slate-400 py-4 text-center">Buy the same item at different stores to compare them.</p>
              ) : (
                <>
                  <div className="flex flex-wrap gap-2 mb-3 text-sm">
                    {stores.stores.map((s) => (
                      <span key={s.merchant} className="border border-slate-200 rounded px-2 py-1">
                        <strong>{s.merchant}</strong> cheapest for {s.cheapest_for} item{s.cheapest_for > 1 ? "s" : ""}
                      </span>
                    ))}
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="text-left text-slate-500 border-b">
                          <th className="px-3 py-2">Item</th>
                          <th className="px-3 py-2">Cheapest</th>
                          <th className="px-3 py-2">Other stores</th>
                          <th className="px-3 py-2 text-right">You'd save</th>
                        </tr>
                      </thead>
                      <tbody>
                        {stores.items.map((i) => (
                          <tr key={i.product_id} className="border-b last:border-0">
                            <td className="px-3 py-2">{i.name}</td>
                            <td className="px-3 py-2 whitespace-nowrap">
                              <strong>{i.stores[0].merchant}</strong> {fmt(i.stores[0].price)}<span className="text-xs text-slate-400"> /{i.unit}</span>
                            </td>
                            <td className="px-3 py-2 text-slate-600">
                              {i.stores.slice(1).map((s) => `${s.merchant} ${fmt(s.price)}`).join(" · ")}
                            </td>
                            <td className="px-3 py-2 text-right">up to {Number(i.saving_pct).toFixed(0)}%</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </Section>
          )}
        </>
      )}

      <Section
        title="Official CPI"
        subtitle="Monthly index values (e.g. All-India CPI Combined from MoSPI's press release) to compare with your basket. Add the same month a year earlier for the year-on-year rate."
      >
        <form onSubmit={saveCpi} className="flex flex-wrap items-end gap-2 text-sm mb-3">
          <label className="block">
            <span className="block text-xs text-slate-500 mb-1">Month</span>
            <input type="month" required value={cpiForm.month} onChange={(e) => setCpiForm({ ...cpiForm, month: e.target.value })}
              className="border border-slate-300 rounded px-2 py-1" />
          </label>
          <label className="block">
            <span className="block text-xs text-slate-500 mb-1">Index value</span>
            <input type="number" step="0.01" min="0.01" required value={cpiForm.value} onChange={(e) => setCpiForm({ ...cpiForm, value: e.target.value })}
              className="w-28 border border-slate-300 rounded px-2 py-1" />
          </label>
          <button type="submit" className="bg-slate-900 text-white rounded px-3 py-1">Save</button>
        </form>
        {cpi.length > 0 && (
          <div className="flex flex-wrap gap-2 text-sm">
            {cpi.map((c) => (
              <span key={c.month} className="border border-slate-200 rounded px-2 py-1">
                {c.month}: {Number(c.value).toFixed(1)}
                <button onClick={() => run(() => api.del(`/inflation/cpi/${c.month}`))} aria-label={`Remove CPI for ${c.month}`}
                  className="ml-2 text-rose-500 hover:text-rose-700">×</button>
              </span>
            ))}
          </div>
        )}
      </Section>
    </div>
  );
}

function ItemHistory({ history, onClose }) {
  // One series per store, colours by store order of first appearance.
  const stores = [...new Set(history.observations.map((o) => o.merchant))];
  const shown = stores.slice(0, SERIES.length);
  const points = (pick) =>
    history.observations
      .filter(pick)
      .map((o) => ({ t: new Date(o.date).getTime(), price: Number(o.price), merchant: o.merchant, date: o.date, pack: `${Number(o.quantity)} × ${Number(o.pack_size)}` }));
  const month = (t) => new Date(t).toISOString().slice(0, 7);

  return (
    <div className="mt-4 border-t pt-4">
      <div className="flex items-center justify-between mb-2">
        <h4 className="text-sm font-semibold text-slate-600">{history.name}: price per {history.unit}, every purchase</h4>
        <button onClick={onClose} className="text-xs text-slate-500 hover:text-slate-900">Close</button>
      </div>
      <ResponsiveContainer width="100%" height={240}>
        <ScatterChart>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
          <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} tickFormatter={month} tick={{ fontSize: 11 }} name="Date" />
          <YAxis dataKey="price" tick={{ fontSize: 11 }} domain={["auto", "auto"]} name="Price" />
          <ZAxis range={[64, 64]} />
          <Tooltip content={<PurchaseTooltip unit={history.unit} />} />
          {stores.length > 1 && <Legend />}
          {shown.map((s, i) => (
            <Scatter key={s} name={s} data={points((o) => o.merchant === s)} fill={SERIES[i]} stroke="#fff" strokeWidth={2} />
          ))}
          {stores.length > shown.length && (
            <Scatter name="Other stores" data={points((o) => !shown.includes(o.merchant))} fill={OTHER} stroke="#fff" strokeWidth={2} />
          )}
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}

function PurchaseTooltip({ active, payload, unit }) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload;
  return (
    <div className="bg-white border border-slate-200 rounded shadow px-2 py-1 text-xs">
      <p className="font-medium">{p.merchant}</p>
      <p>{p.date}</p>
      <p>{p.price.toFixed(2)} / {unit} · bought {p.pack}</p>
    </div>
  );
}

function Section({ title, subtitle, children }) {
  return (
    <div className="bg-white rounded-lg shadow p-4">
      <h3 className="text-sm font-semibold text-slate-600">{title}</h3>
      {subtitle && <p className="text-xs text-slate-400 mb-3">{subtitle}</p>}
      {children}
    </div>
  );
}

function Tile({ label, value, hint, empty }) {
  return (
    <div className="bg-white rounded-lg shadow p-4">
      <p className="text-xs uppercase tracking-wide text-slate-400">{label}</p>
      <p className="text-2xl font-semibold mt-1">{value}</p>
      <p className="text-xs text-slate-400 mt-1">{empty || hint}</p>
    </div>
  );
}
