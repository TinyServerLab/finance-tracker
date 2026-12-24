import React, { useEffect, useState } from "react";
import { api } from "../api/client.js";

const empty = { name: "", kind: "goal", target_amount: "", monthly_amount: "", starts_on: "", due_date: "" };
const fmt = (v) => Number(v || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const monthName = (d) => new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "numeric" });
// Local date, not UTC: toISOString() gives yesterday before 05:30 IST.
const today = () => new Date().toLocaleDateString("en-CA");

export default function Goals() {
  const [goals, setGoals] = useState([]);
  const [form, setForm] = useState(empty);
  const [editingId, setEditingId] = useState(null);
  const [amounts, setAmounts] = useState({});
  const [error, setError] = useState("");

  const load = async () => setGoals(await api.get("/goals"));
  useEffect(() => { load().catch((e) => setError(e.message)); }, []);

  async function run(fn) {
    setError("");
    try {
      await fn();
      await load();
    } catch (err) {
      setError(typeof err.message === "string" ? err.message : "Request failed");
    }
  }

  function submit(e) {
    e.preventDefault();
    const body = {
      ...form,
      target_amount: Number(form.target_amount),
      monthly_amount: Number(form.monthly_amount || 0),
      starts_on: form.starts_on || null,
      due_date: form.due_date || null,
    };
    run(async () => {
      if (editingId) await api.patch(`/goals/${editingId}`, body);
      else await api.post("/goals", body);
      setForm(empty);
      setEditingId(null);
    });
  }

  function edit(g) {
    setEditingId(g.id);
    setForm(Object.fromEntries(Object.keys(empty).map((k) => [k, g[k] ?? ""])));
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  const move = (g, sign) => {
    const amount = Number(amounts[g.id] ?? g.monthly_amount);
    if (!(amount > 0)) return setError(`Enter an amount above 0 for ${g.name}.`);
    run(async () => {
      await api.post(`/goals/${g.id}/entries`, { amount: sign * amount, entry_date: today() });
      setAmounts((a) => ({ ...a, [g.id]: undefined }));
    });
  };

  const remove = (g) => {
    if (confirm(`Delete "${g.name}" and its history?`)) run(() => api.del(`/goals/${g.id}`));
  };

  const field = (key, label, props) => (
    <div>
      <label htmlFor={`goal-${key}`} className="block text-xs text-slate-500 mb-1">{label}</label>
      <input id={`goal-${key}`} value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })}
        className="w-full border border-slate-300 rounded px-2 py-1.5 text-sm" {...props} />
    </div>
  );

  const monthly = goals.filter((g) => Number(g.remaining) > 0).reduce((s, g) => s + Number(g.monthly_amount), 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xl font-semibold">Goals and pots</h2>
        <div className="text-sm text-slate-500">
          Set aside <span className="font-medium text-slate-900">{fmt(goals.reduce((s, g) => s + Number(g.saved), 0))}</span> ·
          Planned <span className="font-medium text-slate-900">{fmt(monthly)}</span> a month
        </div>
      </div>

      {error && <div className="text-sm text-red-700 bg-red-50 border border-red-200 rounded px-3 py-2">{error}</div>}

      <form onSubmit={submit} className="bg-white rounded-lg shadow p-4 grid grid-cols-2 sm:grid-cols-4 gap-3 items-end">
        {field("name", "Name", { required: true, placeholder: "e.g. Emergency fund" })}
        <div>
          <label htmlFor="goal-kind" className="block text-xs text-slate-500 mb-1">Type</label>
          <select id="goal-kind" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}
            className="w-full border border-slate-300 rounded px-2 py-1.5 text-sm">
            <option value="goal">Savings goal</option>
            <option value="pot">Yearly bill pot</option>
          </select>
        </div>
        {field("target_amount", "Target", { type: "number", min: "0.01", step: "0.01", required: true })}
        {field("monthly_amount", "Per month", { type: "number", min: "0", step: "0.01" })}
        {field("starts_on", "Starts (optional)", { type: "date" })}
        {field("due_date", "Due (optional)", { type: "date" })}
        <div className="flex gap-2">
          <button type="submit" className="bg-slate-900 text-white rounded px-4 py-1.5 text-sm">{editingId ? "Save" : "Add"}</button>
          {editingId && (
            <button type="button" onClick={() => { setForm(empty); setEditingId(null); }}
              className="border border-slate-300 rounded px-4 py-1.5 text-sm">Cancel</button>
          )}
        </div>
      </form>

      {[["goal", "Savings goals"], ["pot", "Yearly bill pots"]].map(([kind, title]) => {
        const list = goals.filter((g) => g.kind === kind);
        return (
          <div key={kind} className="bg-white rounded-lg shadow p-4">
            <h3 className="text-sm font-semibold text-slate-600 mb-2">{title}</h3>
            {list.length === 0 && <p className="text-sm text-slate-400 py-4 text-center">None yet.</p>}
            <div className="divide-y">
              {list.map((g) => {
                const share = Math.min(Number(g.saved) / Number(g.target_amount), 1) * 100;
                const full = Number(g.remaining) === 0;
                const short = g.needed_per_month !== null && Number(g.needed_per_month) > Number(g.monthly_amount);
                return (
                  <div key={g.id} className="py-3">
                    <div className="flex flex-wrap justify-between gap-2 text-sm mb-1">
                      <span className="font-medium">{g.name}</span>
                      <span className="text-slate-500">{fmt(g.saved)} / {fmt(g.target_amount)}</span>
                    </div>
                    <div className="h-2 bg-slate-100 rounded">
                      <div className="h-2 rounded bg-emerald-500" style={{ width: `${share}%` }} />
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2 mt-2 text-xs text-slate-500">
                      <span>
                        {full ? "Full" : g.finish_month ? `Full in ${monthName(g.finish_month)} at ${fmt(g.monthly_amount)} a month` : "No monthly amount set"}
                        {g.due_date && ` · due ${g.due_date}`}
                        {short && <span className="text-rose-600"> · needs {fmt(g.needed_per_month)} a month to be ready</span>}
                      </span>
                      <span className="flex items-center gap-2">
                        <input type="number" min="0.01" step="0.01" aria-label={`Amount for ${g.name}`}
                          value={amounts[g.id] ?? g.monthly_amount} onChange={(e) => setAmounts({ ...amounts, [g.id]: e.target.value })}
                          className="w-28 border border-slate-300 rounded px-2 py-1" />
                        <button onClick={() => move(g, 1)} className="border border-slate-300 rounded px-2 py-1 hover:bg-slate-50">Add</button>
                        <button onClick={() => move(g, -1)} className="border border-slate-300 rounded px-2 py-1 hover:bg-slate-50">Take out</button>
                        <button onClick={() => edit(g)} className="hover:text-slate-900">Edit</button>
                        <button onClick={() => remove(g)} className="text-rose-500 hover:text-rose-700">Delete</button>
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        );
      })}
    </div>
  );
}
