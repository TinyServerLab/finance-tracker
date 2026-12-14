import React, { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client.js";

// Phone photos are often 5-15 MB; the receipt reader takes up to 5 MB and
// reads text fine at this size. Decoding also turns HEIC into JPEG where the
// browser can open HEIC (Safari).
const MAX_EDGE = 2400;

async function shrink(file) {
  if (!file.type.startsWith("image/")) return file;
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
    return blob ? new File([blob], "receipt.jpg", { type: "image/jpeg" }) : file;
  } catch {
    return file; // browser can't decode it; let the server say what it accepts
  }
}

export default function ScanReceiptButton({ onError }) {
  const input = useRef(null);
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);

  async function handleFile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    onError?.("");
    try {
      const fd = new FormData();
      fd.append("file", await shrink(file));
      const { id } = await api.upload("/receipts", fd);
      navigate(`/receipts/${id}`);
    } catch (err) {
      onError?.(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <input ref={input} type="file" accept="image/*,application/pdf" onChange={handleFile} className="hidden" />
      <button
        type="button"
        disabled={busy}
        onClick={() => input.current?.click()}
        className="bg-emerald-600 hover:bg-emerald-700 disabled:opacity-60 text-white rounded px-4 py-1.5 text-sm"
      >
        {busy ? "Uploading…" : "📷 Scan receipt"}
      </button>
    </>
  );
}
