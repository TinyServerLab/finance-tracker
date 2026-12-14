import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client.js";
import { TAX_SECTIONS } from "./Receipts.jsx";

const input = "w-full border border-slate-300 rounded px-2 py-1.5 text-sm";
const cell = "border border-slate-300 rounded px-1.5 py-1 text-sm";

export default function ReceiptReview() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [draft, setDraft] = useState(null);
  const [categories, setCategories] = useState([]);
  const [sources, setSources] = useState([]);
  const [form, setForm] = useState(null);
  const [items, setItems] = useState([]);
  const [linkId, setLinkId] = useState(null);
  const [fileUrl, setFileUrl] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [reading, setReading] = useState(null); // { status, error } while not yet a draft
  const [elapsed, setElapsed] = useState(0);

  // The receipt is read in the background (a local model can take minutes):
  // poll until it's a draft, failed, or already saved.
  useEffect(() => {
    let cancelled = false;
    let timer;
    const started = Date.now();
    async function poll() {
      try {
        const s = await api.get(`/receipts/${id}/status`);
        if (cancelled) return;
        setReading(s);
        setElapsed(Math.round((Date.now() - started) / 1000));
        if (s.status === "processing") timer = setTimeout(poll, 2000);
      } catch (e) {
        if (!cancelled) setError(e.message);
      }
    }
    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [id]);

  useEffect(() => {
    if (reading?.status !== "draft") return;
    let url = "";
    Promise.all([api.get(`/receipts/${id}/draft`), api.get("/categories"), api.get("/sources")])
      .then(([d, cats, srcs]) => {
        setDraft(d);
        setCategories(cats.filter((c) => c.type === "expense"));
        setSources(srcs);
        setItems(d.items);
        setForm({
          merchant: d.merchant,
          receipt_date: d.receipt_date || new Date().toISOString().slice(0, 10),
          amount: d.total ?? "",
          category_id: d.category_id ? String(d.category_id) : "",
          source_id: "",
          note: "",
          tax_section: "",
        });
        return api.raw(`/receipts/${id}/file`);
      })
      .then((res) => res.blob())
      .then((blob) => {
        url = URL.createObjectURL(blob);
        setFileUrl(url);
      })
      .catch((e) => setError(e.message));
    return () => url && URL.revokeObjectURL(url);
  }, [id, reading?.status]);

  const setItem = (i, patch) => setItems(items.map((it, j) => (j === i ? { ...it, ...patch } : it)));
  const addItem = () =>
    setItems([...items, { raw_name: "", product_name: "", product_group: "Other", base_unit: "pc", pack_size: 1, quantity: 1, line_total: "" }]);

  const itemsTotal = items.reduce((s, it) => s + Number(it.line_total || 0), 0);
  const mismatch = items.length > 0 && form && Math.abs(itemsTotal - Number(form.amount || 0)) > 1;

  async function handleSave(e) {
    e.preventDefault();
    setError("");
    setSaving(true);
    const payload = {
      merchant: form.merchant.trim(),
      receipt_date: form.receipt_date,
      tax_section: form.tax_section || null,
      items: items.map((it) => ({
        raw_name: it.raw_name || it.product_name,
        product_name: it.product_name,
        product_group: it.product_group,
        base_unit: it.base_unit,
        pack_size: Number(it.pack_size),
        quantity: Number(it.quantity),
        line_total: Number(it.line_total),
      })),
    };
    if (linkId) {
      payload.link_transaction_id = linkId;
    } else {
      payload.transaction = {
        amount: Number(form.amount),
        txn_date: form.receipt_date,
        category_id: Number(form.category_id),
        source_id: Number(form.source_id),
        type: "expense",
        note: form.note || form.merchant,
        recurring: false,
      };
    }
    try {
      await api.post(`/receipts/${id}/confirm`, payload);
      navigate("/transactions");
    } catch (err) {
      setError(err.message);
      setSaving(false);
    }
  }

  async function handleDiscard() {
    if (!confirm("Discard this scanned receipt?")) return;
    try {
      await api.del(`/receipts/${id}`);
      navigate("/transactions");
    } catch (err) {
      setError(err.message);
    }
  }

  if (!form) {
    return (
      <div className="space-y-3">
        <h2 className="text-xl font-semibold">Review receipt</h2>
        {reading?.status === "processing" && !error && (
          <div className="bg-white rounded-lg shadow p-4 text-sm text-slate-600" role="status">
            Reading receipt… {elapsed} s
            <p className="text-xs text-slate-400 mt-1">
              The local reader can take a few minutes. You can leave this page; the receipt waits under{" "}
              <Link to="/receipts" className="underline">Receipts</Link>.
            </p>
          </div>
        )}
        {reading?.status === "failed" && (
          <div className="text-sm text-red-700 bg-red-50 border border-red-200 rounded px-3 py-2 space-y-2">
            <p>{reading.error}</p>
            <button type="button" onClick={handleDiscard} className="border border-red-300 rounded px-3 py-1 text-xs bg-white">
              Discard and enter it by hand
            </button>
          </div>
        )}
        {reading?.status === "confirmed" && (
          <p className="text-sm text-slate-500">
            This receipt is already saved. <Link to="/receipts" className="underline">See receipts</Link>
          </p>
        )}
        {error ? (
          <div className="text-sm text-red-700 bg-red-50 border border-red-200 rounded px-3 py-2">
            {error} <Link to="/transactions" className="underline ml-1">Back to transactions</Link>
          </div>
        ) : (
          reading?.status === "draft" && <p className="text-sm text-slate-400">Loading…</p>
        )}
      </div>
    );
  }

  const categoryName = (cid) => categories.find((c) => c.id === cid)?.name || "—";

  return (
    <form onSubmit={handleSave} className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Review receipt</h2>
        <p className="text-xs text-slate-400">Check what was read before saving. Nothing is recorded until you save.</p>
      </div>

      {error && <div className="text-sm text-red-700 bg-red-50 border border-red-200 rounded px-3 py-2">{error}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="bg-white rounded-lg shadow p-2 lg:order-2">
          {!fileUrl ? (
            <p className="text-sm text-slate-400 p-4 text-center">Loading image…</p>
          ) : draft.media_type === "application/pdf" ? (
            <iframe src={fileUrl} title="Receipt" className="w-full h-[32rem] rounded" />
          ) : (
            <img src={fileUrl} alt="Scanned receipt" className="w-full max-h-[40rem] object-contain rounded" />
          )}
        </div>

        <div className="lg:col-span-2 space-y-4">
          {draft.possible_duplicates.length > 0 && (
            <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-sm space-y-2">
              <p className="font-medium text-amber-800">This purchase may already be recorded:</p>
              {draft.possible_duplicates.map((t) => (
                <label key={t.id} className="flex items-center gap-2">
                  <input type="radio" name="link" checked={linkId === t.id} onChange={() => setLinkId(t.id)} />
                  {t.txn_date} · {Number(t.amount).toFixed(2)} · {categoryName(t.category_id)}
                  {t.note && <span className="text-slate-500">· {t.note}</span>}
                </label>
              ))}
              <label className="flex items-center gap-2">
                <input type="radio" name="link" checked={linkId === null} onChange={() => setLinkId(null)} />
                No, record it as a new expense
              </label>
              {linkId && <p className="text-xs text-amber-700">The receipt and its items will be attached to that expense instead.</p>}
            </div>
          )}

          <div className="bg-white rounded-lg shadow p-4 grid grid-cols-2 sm:grid-cols-3 gap-3">
            <Field label="Store">
              <input required maxLength={150} list="known-merchants" value={form.merchant}
                onChange={(e) => setForm({ ...form, merchant: e.target.value })} className={input} />
              <datalist id="known-merchants">
                {draft.known_merchants.map((m) => <option key={m} value={m} />)}
              </datalist>
            </Field>
            <Field label="Date">
              <input type="date" required value={form.receipt_date}
                onChange={(e) => setForm({ ...form, receipt_date: e.target.value })} className={input} />
            </Field>
            {!linkId && (
              <>
                <Field label="Amount paid">
                  <input type="number" step="0.01" min="0.01" required value={form.amount}
                    onChange={(e) => setForm({ ...form, amount: e.target.value })} className={input} />
                </Field>
                <Field label="Category">
                  <select required value={form.category_id} onChange={(e) => setForm({ ...form, category_id: e.target.value })} className={input}>
                    <option value="" disabled>Choose…</option>
                    {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                </Field>
                <Field label="Paid with">
                  <select required value={form.source_id} onChange={(e) => setForm({ ...form, source_id: e.target.value })} className={input}>
                    <option value="" disabled>Choose…</option>
                    {sources.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </select>
                </Field>
                <Field label="Note">
                  <input value={form.note} placeholder={form.merchant}
                    onChange={(e) => setForm({ ...form, note: e.target.value })} className={input} />
                </Field>
              </>
            )}
            <Field label="Tax deduction">
              <select value={form.tax_section} onChange={(e) => setForm({ ...form, tax_section: e.target.value })} className={input}>
                <option value="">None</option>
                {TAX_SECTIONS.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </select>
            </Field>
          </div>
        </div>
      </div>

      <div className="bg-white rounded-lg shadow p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2 mb-2">
          <h3 className="text-sm font-semibold text-slate-600">Items ({items.length})</h3>
          <p className="text-xs text-slate-400">
            Used to track each item's price over time. Size is per pack; loose goods: the weight bought, quantity 1.
          </p>
        </div>
        {mismatch && (
          <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded px-2 py-1 mb-2">
            Items add up to {itemsTotal.toFixed(2)} but the amount paid is {Number(form.amount || 0).toFixed(2)}.
            Bill-level taxes or discounts explain small gaps; a large one may mean a line was missed.
          </p>
        )}
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-slate-500 border-b">
                <th className="px-2 py-2">Product</th>
                <th className="px-2 py-2">Group</th>
                <th className="px-2 py-2">Size</th>
                <th className="px-2 py-2">Qty</th>
                <th className="px-2 py-2 text-right">Line total</th>
                <th className="px-2 py-2"></th>
              </tr>
            </thead>
            <tbody>
              {items.map((it, i) => (
                <tr key={i} className="border-b last:border-0 align-top">
                  <td className="px-2 py-1.5 min-w-[12rem]">
                    <input required maxLength={150} aria-label="Product name" value={it.product_name}
                      onChange={(e) => setItem(i, { product_name: e.target.value, product_id: null })} className={`${cell} w-full`} />
                    <p className="text-[11px] text-slate-400 mt-0.5 truncate">
                      {it.product_id && <span className="text-emerald-600 mr-1">seen before ·</span>}
                      {it.raw_name}
                    </p>
                  </td>
                  <td className="px-2 py-1.5">
                    <select aria-label="Group" value={it.product_group} onChange={(e) => setItem(i, { product_group: e.target.value })} className={cell}>
                      {draft.product_groups.map((g) => <option key={g}>{g}</option>)}
                    </select>
                  </td>
                  <td className="px-2 py-1.5 whitespace-nowrap">
                    <input type="number" step="any" min="0.001" required aria-label="Pack size" value={it.pack_size}
                      onChange={(e) => setItem(i, { pack_size: e.target.value })} className={`${cell} w-20`} />
                    <select aria-label="Unit" value={it.base_unit} onChange={(e) => setItem(i, { base_unit: e.target.value })} className={`${cell} ml-1`}>
                      <option value="g">g</option>
                      <option value="ml">ml</option>
                      <option value="pc">pc</option>
                    </select>
                  </td>
                  <td className="px-2 py-1.5">
                    <input type="number" step="any" min="0.001" required aria-label="Quantity" value={it.quantity}
                      onChange={(e) => setItem(i, { quantity: e.target.value })} className={`${cell} w-16`} />
                  </td>
                  <td className="px-2 py-1.5 text-right">
                    <input type="number" step="0.01" min="0" required aria-label="Line total" value={it.line_total}
                      onChange={(e) => setItem(i, { line_total: e.target.value })} className={`${cell} w-24 text-right`} />
                  </td>
                  <td className="px-2 py-1.5 text-right">
                    <button type="button" aria-label="Remove item" onClick={() => setItems(items.filter((_, j) => j !== i))}
                      className="text-rose-500 hover:text-rose-700 text-xs">Remove</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <button type="button" onClick={addItem} className="mt-2 text-xs border border-slate-300 rounded px-2 py-1 hover:bg-slate-50">
          + Add item
        </button>
      </div>

      <div className="flex gap-2">
        <button type="submit" disabled={saving} className="bg-slate-900 disabled:opacity-60 text-white rounded px-4 py-1.5 text-sm">
          {saving ? "Saving…" : linkId ? "Attach to existing expense" : "Save expense"}
        </button>
        <button type="button" onClick={handleDiscard} className="border border-slate-300 rounded px-4 py-1.5 text-sm">
          Discard
        </button>
      </div>
    </form>
  );
}

function Field({ label, children }) {
  return (
    <label className="block">
      <span className="block text-xs text-slate-500 mb-1">{label}</span>
      {children}
    </label>
  );
}
