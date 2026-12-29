import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { type Any, api, ApiError, Card, Table, Tag, when } from "../core";

// Pending inspections live in IndexedDB until the server confirms them. The client id makes a repeated send harmless.
const open = () => new Promise<IDBDatabase>((ok, no) => { const r = indexedDB.open("idss-field", 1); r.onupgradeneeded = () => { r.result.createObjectStore("queue", { keyPath: "client_uuid" }); r.result.createObjectStore("cache"); }; r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
const tx = async <R,>(store: string, mode: IDBTransactionMode, f: (s: IDBObjectStore) => IDBRequest<R>) => { const db = await open(); return new Promise<R>((ok, no) => { const t = db.transaction(store, mode); const r = f(t.objectStore(store)); t.oncomplete = () => { db.close(); ok(r.result); }; t.onerror = () => { db.close(); no(t.error); }; }); };

async function shrink(f: File): Promise<string> {
  const img = await createImageBitmap(f); const k = Math.min(1, 1280 / Math.max(img.width, img.height)); const c = document.createElement("canvas"); c.width = img.width * k; c.height = img.height * k; c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height); return c.toDataURL("image/jpeg", 0.75);
}

export default function Field() {
  const { t } = useTranslation(); const blank = { reach_id: "", condition: "good", op_status: "running", notes: "", lat: null as number | null, lon: null as number | null, photo_base64: null as string | null };
  const [reaches, setReaches] = useState<Any[]>([]); const [queue, setQueue] = useState<Any[]>([]); const [v, setV] = useState(blank); const [msg, setMsg] = useState<[string, string] | null>(null); const [online, setOnline] = useState(navigator.onLine);
  const refresh = async () => setQueue(await tx("queue", "readonly", (s) => s.getAll()));
  const send = async () => {
    for (const x of await tx<Any[]>("queue", "readonly", (s) => s.getAll())) {
      const { error, code, ...body } = x;
      try { await api("/canals/inspections", body); await tx("queue", "readwrite", (s) => s.delete(x.client_uuid)); }
      catch (e: Any) { if (e instanceof ApiError && e.status !== 401 && e.status < 500) await tx("queue", "readwrite", (s) => s.put({ ...x, error: e.message })); else break; }
    }
    await refresh();
  };
  useEffect(() => {
    api("/canals/reaches").then(async (d) => { const l = d.map((r: Any) => ({ id: r.id, code: r.code })); setReaches(l); await tx("cache", "readwrite", (s) => s.put(l, "reaches")); }, async () => setReaches((await tx<Any[]>("cache", "readonly", (s) => s.get("reaches"))) ?? []));
    refresh().then(() => { if (navigator.onLine) send(); });
    const up = () => { setOnline(true); send(); }, down = () => setOnline(false); addEventListener("online", up); addEventListener("offline", down); return () => { removeEventListener("online", up); removeEventListener("offline", down); };
  }, []);
  return <>{!online && <p className="msg info" role="status">{t("offline")}</p>}
    <Card title={t("field")}>{!reaches.length && <p className="muted">{t("reachListNote")}</p>}
      <form className="form" onSubmit={async (e) => { e.preventDefault(); const r = reaches.find((x) => x.id === Number(v.reach_id)); try { await tx("queue", "readwrite", (s) => s.put({ ...v, reach_id: Number(v.reach_id), code: r?.code, client_uuid: `${Date.now()}-${Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("")}`, inspected_at: new Date().toISOString() })); } catch (x: Any) { setMsg(["bad", String(x)]); return; } setV({ ...blank }); setMsg(["good", t("saved")]); await refresh(); if (navigator.onLine) await send(); }}>
        <label><span>{t("reach")}</span><select required value={v.reach_id} onChange={(e) => setV({ ...v, reach_id: e.target.value })}><option value="" />{reaches.map((r) => <option key={r.id} value={r.id}>{r.code}</option>)}</select></label>
        <label><span>{t("condition")}</span><select value={v.condition} onChange={(e) => setV({ ...v, condition: e.target.value })}>{["good", "fair", "poor"].map((x) => <option key={x} value={x}>{t(x)}</option>)}</select></label>
        <label><span>{t("opState")}</span><select value={v.op_status} onChange={(e) => setV({ ...v, op_status: e.target.value })}>{["running", "closed", "breach", "silted"].map((x) => <option key={x} value={x}>{t(x)}</option>)}</select></label>
        <label><span>{t("note")}</span><textarea rows={2} maxLength={2000} value={v.notes} onChange={(e) => setV({ ...v, notes: e.target.value })} /></label>
        <label><span>{t("photo")}</span><input type="file" accept="image/*" capture="environment" onChange={async (e) => { const f = e.target.files?.[0]; try { setV({ ...v, photo_base64: f ? await shrink(f) : null }); } catch (x: Any) { setMsg(["bad", String(x)]); } }} /></label>
        <div><button type="button" onClick={() => navigator.geolocation.getCurrentPosition((p) => setV((o) => ({ ...o, lat: p.coords.latitude, lon: p.coords.longitude })), (e) => setMsg(["bad", e.message]), { enableHighAccuracy: true, timeout: 20000 })}>{t("gps")}</button> {v.lat != null && <span>{v.lat.toFixed(5)}, {v.lon!.toFixed(5)}</span>}</div>
        {msg && <p className={"msg " + msg[0]} role="status">{msg[1]}</p>}<button className="primary">{t("addEntry")}</button></form></Card>
    {queue.length > 0 && <Card title={`${t("pending")} (${queue.length})`} tools={<button disabled={!online} onClick={send}>{t("sendNow")}</button>}><Table rows={queue} cols={[{ k: "code", h: t("reach") }, { k: "inspected_at", h: t("date"), r: (r) => when(r.inspected_at) }, { k: "op_status", h: t("status"), r: (r) => <Tag v={r.op_status} /> }, { k: "error", h: t("errors"), r: (r) => r.error ? <>{r.error} <button onClick={async () => { await tx("queue", "readwrite", (s) => s.delete(r.client_uuid)); refresh(); }}>✕</button></> : "" }]} /></Card>}</>;
}
