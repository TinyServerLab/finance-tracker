import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client.js";
import ScanReceiptButton from "../components/ScanReceiptButton.jsx";

export const TAX_SECTIONS = [
  { value: "80C", label: "80C · tuition fees, LIC, ELSS" },
  { value: "80D", label: "80D · health insurance, check-ups" },
  { value: "80G", label: "80G · donations" },
  { value: "HRA", label: "HRA · rent" },
];

// Indian financial year: 1 April to 31 March.
function currentFyStart() {
  const now = new Date();
  return now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
}
const fyBounds = (y) => ({ start: `${y}-04-01`, end: `${y + 1}-03-31` });

async function download(path, filename) {
  const res = await api.raw(path);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export default function Receipts() {
  const [fy, setFy] = useState(currentFyStart());
  const [filter, setFilter] = useState("");
  const [items, setItems] = useState([]);
  const [pending, setPending] = useState([]);
  const [error, setError] = useState("");

  const { start, end } = fyBounds(fy);

  async function load() {
    const q = new URLSearchParams({ start, end });
    if (filter) q.set("tax_section", filter);
    const [list, waiting] = await Promise.all([api.get(`/receipts?${q}`), api.get("/receipts?pending=true")]);
    setItems(list);
    setPending(waiting);
  }
  useEffect(() => { load().catch((e) => setError(e.message)); }, [fy, filter]);

  async function run(fn) {
    setError("");
    try {
      await fn();
      await load();
    } catch (err) {
      setError(err.message);
    }
  }

  const setSection = (r, value) => run(() => api.patch(`/receipts/${r.id}`, { tax_section: value || null }));
  const remove = (r) => {
    const message = r.status === "confirmed"
      ? "Delete this receipt? Its items leave the price history; the expense itself is kept."
      : "Discard this scanned receipt?";
    if (!confirm(message)) return;
    run(() => api.del(`/receipts/${r.id}`));
  };

  const taxTotal = items.filter((r) => r.tax_section).reduce((s, r) => s + Number(r.total || 0), 0);
  const fyOptions = Array.from({ length: 5 }, (_, i) => currentFyStart() - i);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Receipts</h2>
        <ScanReceiptButton onError={setError} />
      </div>

      {error && <div className="text-sm text-red-700 bg-red-50 border border-red-200 rounded px-3 py-2">{error}</div>}

      {pending.length > 0 && (
        <div className="bg-white rounded-lg shadow p-4">
          <h3 className="text-sm font-semibold text-slate-600 mb-2">Waiting for review</h3>
          <div className="divide-y">
            {pending.map((r) => (
              <div key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <span>
                  {r.merchant || `Receipt #${r.id}`}{" "}
                  <span className="text-slate-400">· scanned {new Date(r.created_at).toLocaleString()}</span>
                </span>
                <span className="flex items-center gap-3">
                  <span className={r.status === "failed" ? "text-rose-600" : "text-slate-500"}>
                    {r.status === "processing" ? "Reading…" : r.status === "failed" ? "Couldn't read" : "Ready"}
                  </span>
                  <Link to={`/receipts/${r.id}`} className="text-xs border border-slate-300 rounded px-2 py-1 hover:bg-slate-50">
                    {r.status === "draft" ? "Review" : "Open"}
                  </Link>
                  <button onClick={() => remove(r)} className="text-rose-500 hover:text-rose-700 text-xs">Discard</button>
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <label className="text-slate-500" htmlFor="fy">Financial year</label>
        <select id="fy" value={fy} onChange={(e) => setFy(Number(e.target.value))} className="border border-slate-300 rounded px-2 py-1">
          {fyOptions.map((y) => <option key={y} value={y}>FY {y}-{String(y + 1).slice(2)}</option>)}
        </select>
        <label className="text-slate-500 ml-2" htmlFor="tax-filter">Show</label>
        <select id="tax-filter" value={filter} onChange={(e) => setFilter(e.target.value)} className="border border-slate-300 rounded px-2 py-1">
          <option value="">All receipts</option>
          <option value="any">Tax deductible only</option>
          {TAX_SECTIONS.map((t) => <option key={t.value} value={t.value}>{t.value} only</option>)}
        </select>
        <button
          onClick={() => run(() => download(`/receipts/tax-export?start=${start}&end=${end}`, `tax_receipts_FY${fy}.csv`))}
          className="ml-auto border border-slate-300 rounded px-3 py-1 hover:bg-slate-50"
        >
          Export tax receipts (CSV)
        </button>
      </div>

      <p className="text-xs text-slate-400">
        Tag receipts that support an income-tax deduction so they're ready at filing time.
        Tax-tagged total in this list: {taxTotal.toFixed(2)}.
      </p>

      <div className="bg-white rounded-lg shadow overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-slate-500 border-b">
              <th className="px-3 py-2">Date</th>
              <th className="px-3 py-2">Store</th>
              <th className="px-3 py-2 text-right">Amount</th>
              <th className="px-3 py-2">Tax deduction</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {items.map((r) => (
              <tr key={r.id} className="border-b last:border-0 hover:bg-slate-50">
                <td className="px-3 py-2">{r.receipt_date}</td>
                <td className="px-3 py-2">{r.merchant}</td>
                <td className="px-3 py-2 text-right">{Number(r.total || 0).toFixed(2)}</td>
                <td className="px-3 py-2">
                  <select aria-label={`Tax deduction for ${r.merchant}`} value={r.tax_section || ""}
                    onChange={(e) => setSection(r, e.target.value)} className="border border-slate-300 rounded px-2 py-1 text-sm">
                    <option value="">None</option>
                    {TAX_SECTIONS.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                  </select>
                </td>
                <td className="px-3 py-2 text-right whitespace-nowrap">
                  <button
                    onClick={() => run(() => download(`/receipts/${r.id}/file`, `receipt_${r.id}_${r.merchant}.${r.media_type.split("/")[1].replace("jpeg", "jpg")}`))}
                    className="text-slate-500 hover:text-slate-900 mr-3 text-xs"
                  >
                    Download
                  </button>
                  <button onClick={() => remove(r)} className="text-rose-500 hover:text-rose-700 text-xs">Delete</button>
                </td>
              </tr>
            ))}
            {items.length === 0 && (
              <tr><td colSpan={5} className="px-3 py-8 text-center text-slate-400">No receipts in this period.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
