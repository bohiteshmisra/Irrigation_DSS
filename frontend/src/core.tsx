import { BarChart, CustomChart, LineChart } from "echarts/charts";
import { GridComponent, LegendComponent, MarkLineComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { createContext, Fragment, type ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

echarts.use([BarChart, CustomChart, LineChart, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent, CanvasRenderer]);

export type Any = any; // API rows are validated on the server
export interface Me { username: string; full_name: string; role: string; perms: string[]; unit: Any; pending: string | null }
export interface Meta { demo_data: boolean; assistant: boolean; basemap_url: string; mfa_enforced: boolean }
export const Ctx = createContext<{ me: Me; meta: Meta }>(null as Any);
export const useMe = () => useContext(Ctx);

export class ApiError extends Error { constructor(public status: number, msg: string) { super(msg); } }

export async function api<R = Any>(path: string, body?: unknown, method?: string): Promise<R> {
  const form = body instanceof FormData;
  const res = await fetch("/api" + path, {
    method: method ?? (body === undefined ? "GET" : "POST"),
    headers: { "X-IDSS": "1", ...(body !== undefined && !form ? { "Content-Type": "application/json" } : {}) },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  });
  if (!res.ok) {
    let d: Any = null;
    try { d = (await res.json()).detail; } catch { /* not JSON */ }
    const msg = Array.isArray(d) ? d.map((e: Any) => `${e.loc?.slice(1).join(".")}: ${e.msg}`).join("; ") : d;
    if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("idss-signed-out"));
    throw new ApiError(res.status, msg || `Error ${res.status}`);
  }
  return res.json();
}

export function useApi<R = Any>(path: string | null) {
  const [s, set] = useState<{ data?: R; error?: string; path?: string | null }>({});
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!path) return;
    let live = true;
    api<R>(path).then((data) => live && set({ data, path }), (e) => live && set({ error: e.message, path }));
    return () => { live = false; };
  }, [path, n]);
  const stale = s.path !== path;
  return { data: stale ? undefined : s.data, error: stale ? undefined : s.error, loading: !!path && stale, reload: useCallback(() => setN((k) => k + 1), []) };
}

/** Name in the current language. */
export function useName() {
  const { i18n } = useTranslation();
  const hi = i18n.language === "hi";
  return useCallback((o: Any, base = "name") => (o ? (hi ? o[`${base}_hi`] : o[`${base}_en`]) ?? "" : ""), [hi]);
}

export const fmt = (v: Any, d = 2) => (v === null || v === undefined || v === "" ? "–" : typeof v === "number" ? v.toLocaleString("en-IN", { maximumFractionDigits: d }) : String(v));
export const day = (s?: string | null) => (s ? s.slice(0, 10) : "–");
export const when = (s?: string | null) => (s ? new Date(s).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "–");
export const isoToday = (add = 0) => { const d = new Date(Date.now() + add * 864e5); return new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };

export function Demo({ show = true }: { show?: boolean }) {
  const { t } = useTranslation();
  return show ? <span className="demo">{t("demo")}</span> : null;
}

export function Card({ title, demo, tools, children, className = "" }: { title?: ReactNode; demo?: boolean; tools?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={"card " + className}>
      {(title || tools) && <header><h2>{title} <Demo show={!!demo} /></h2>{tools && <div className="tools">{tools}</div>}</header>}
      {children}
    </section>
  );
}

export function State({ q, children }: { q: { data?: Any; error?: string; loading: boolean; reload: () => void }; children: (d: Any) => ReactNode }) {
  const { t } = useTranslation();
  if (q.error) return <div className="msg bad" role="alert">{t("failedLoad")}: {q.error} <button onClick={q.reload}>{t("retry")}</button></div>;
  if (q.data === undefined) return <p className="muted" role="status">{t("loading")}</p>;
  return <>{children(q.data)}</>;
}

const ICON: Record<string, string> = { good: "●", warn: "▲", bad: "■", off: "○", info: "◆" };
const TONE: Record<string, string> = {
  ok: "good", met: "good", good: "good", approved: "good", committed: "good", working: "good", done: "good", safe: "good", running: "good",
  short: "warn", fair: "warn", medium: "warn", proposed: "info", validated: "info", candidate: "info", open: "info", semi_critical: "warn", waterlogging_risk: "warn", spike: "warn", flatline: "warn", range: "warn", timestamp: "warn", stale: "warn", low: "info", silted: "warn", falling: "warn",
  tail_short: "bad", breach: "bad", missed: "bad", poor: "bad", high: "bad", escalated: "bad", failed: "bad", failing: "bad", rejected: "bad", infeasible: "bad", breakdown: "bad", critical: "bad", over_exploited: "bad", waterlogged: "bad", saline: "warn",
};
export function Tag({ v, label }: { v?: string | null; label?: string }) {
  const { t } = useTranslation();
  if (!v) return <>–</>;
  const tone = TONE[v] ?? "off";
  return <span className={"tag " + tone}><span aria-hidden>{ICON[tone]}</span> {label ?? t(v, { defaultValue: v.replace(/_/g, " ") })}</span>;
}

export interface Col { k: string; h: string; r?: (row: Any) => ReactNode; num?: boolean }
export function Table({ cols, rows, onRow, selected, caption, max }: { cols: Col[]; rows: Any[]; onRow?: (r: Any) => void; selected?: Any; caption?: string; max?: number }) {
  const { t } = useTranslation();
  const [sort, setSort] = useState<{ k: string; d: 1 | -1 } | null>(null);
  if (!rows.length) return <p className="muted">{t("empty")}</p>;
  const view = sort ? [...rows].sort((a, b) => {
    const x = a[sort.k], y = b[sort.k];
    if (x == null) return 1; if (y == null) return -1;
    return (x > y ? 1 : x < y ? -1 : 0) * sort.d;
  }) : rows;
  return (
    <div className="tablewrap" style={max ? { maxHeight: max } : undefined} tabIndex={0}>
      <table>
        {caption && <caption>{caption}</caption>}
        <thead><tr>{cols.map((c) => (
          <th key={c.k} className={c.num ? "num" : ""} aria-sort={sort?.k === c.k ? (sort.d > 0 ? "ascending" : "descending") : undefined}>
            {rows.length > 1 && c.h && rows.some((r) => r[c.k] !== undefined && typeof r[c.k] !== "object")
              ? <button className="sort" onClick={() => setSort({ k: c.k, d: sort?.k === c.k && sort.d > 0 ? -1 : 1 })}>{c.h}{sort?.k === c.k ? (sort.d > 0 ? " ↑" : " ↓") : ""}</button> : c.h}
          </th>))}</tr></thead>
        <tbody>{view.map((r, i) => (
          <tr key={r.id ?? r.code ?? i} className={(onRow ? "click " : "") + (selected != null && r.id === selected ? "sel" : "")} onClick={onRow && (() => onRow(r))}>
            {cols.map((c, j) => <td key={c.k} className={c.num ? "num" : ""}>
              {onRow && j === 0 ? <button className="link" onClick={(e) => { e.stopPropagation(); onRow(r); }}>{c.r ? c.r(r) : fmt(r[c.k])}</button> : c.r ? c.r(r) : fmt(r[c.k])}
            </td>)}
          </tr>))}</tbody>
      </table>
    </div>
  );
}

export function Pager({ total, limit, offset, set }: { total: number; limit: number; offset: number; set: (o: number) => void }) {
  const { t } = useTranslation();
  if (total <= limit) return null;
  return <div className="pager"><button disabled={!offset} onClick={() => set(Math.max(0, offset - limit))}>{t("prev")}</button>
    <span>{offset + 1}–{Math.min(offset + limit, total)} {t("of")} {total.toLocaleString("en-IN")}</span>
    <button disabled={offset + limit >= total} onClick={() => set(offset + limit)}>{t("next")}</button></div>;
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const { t } = useTranslation();
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog ref={ref} className={wide ? "wide" : ""} onClose={onClose} onCancel={onClose} aria-label={title}>
    <header><h2>{title}</h2><button onClick={onClose} aria-label={t("close")}>✕</button></header>{children}</dialog>;
}

export interface Fld { k: string; label: string; type?: string; options?: [string, string][]; value?: Any; required?: boolean; step?: string; min?: number; max?: number; help?: string }
/** Small form: shows server errors and stays open until saved. */
export function Form({ fields, submit, label, done }: { fields: Fld[]; submit: (v: Any) => Promise<Any>; label: string; done?: (r: Any) => void }) {
  const [v, setV] = useState<Any>(() => Object.fromEntries(fields.map((f) => [f.k, f.value ?? (f.type === "checkbox" ? false : f.options ? f.options[0]?.[0] ?? "" : "")])));
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  return (
    <form className="form" onSubmit={async (e) => {
      e.preventDefault(); setErr(""); setBusy(true);
      const out: Any = {};
      for (const f of fields) out[f.k] = f.type === "number" ? (v[f.k] === "" ? null : Number(v[f.k])) : v[f.k] === "" && !f.required && f.type !== "textarea" ? null : v[f.k];
      try { const r = await submit(out); done?.(r); } catch (x: Any) { setErr(x.message); } finally { setBusy(false); }
    }}>
      {fields.map((f) => (
        <label key={f.k} className={f.type === "checkbox" ? "check" : ""}><span>{f.label}</span>
          {f.options ? <select value={v[f.k]} onChange={(e) => setV({ ...v, [f.k]: e.target.value })}>{f.options.map(([a, b]) => <option key={a} value={a}>{b}</option>)}</select>
            : f.type === "textarea" ? <textarea rows={3} required={f.required} value={v[f.k]} onChange={(e) => setV({ ...v, [f.k]: e.target.value })} />
              : f.type === "checkbox" ? <input type="checkbox" checked={v[f.k]} onChange={(e) => setV({ ...v, [f.k]: e.target.checked })} />
                : <input type={f.type ?? "text"} required={f.required} step={f.step ?? "any"} min={f.min} max={f.max} value={v[f.k]} onChange={(e) => setV({ ...v, [f.k]: e.target.value })} />}
          {f.help && <small>{f.help}</small>}
        </label>))}
      {err && <p className="msg bad" role="alert">{err}</p>}
      <button className="primary" disabled={busy}>{label}</button>
    </form>
  );
}

export const INK = "#33424f", GRID = "#e3e8ec", S1 = "#257de0", S2 = "#f47230";
export function Chart({ option, height = 240, label, demo }: { option: Any; height?: number; label: string; demo?: boolean }) {
  const el = useRef<HTMLDivElement>(null); const ch = useRef<echarts.ECharts | null>(null);
  useEffect(() => {
    const c = echarts.init(el.current!); ch.current = c;
    const ro = new ResizeObserver(() => c.resize()); ro.observe(el.current!);
    return () => { ro.disconnect(); c.dispose(); };
  }, []);
  useEffect(() => {
    const ax = { axisLine: { lineStyle: { color: GRID } }, axisLabel: { color: INK, hideOverlap: true }, splitLine: { lineStyle: { color: GRID } }, axisTick: { show: false } };
    const merge = (a: Any) => (Array.isArray(a) ? a.map((x) => ({ ...ax, ...x })) : { ...ax, ...a });
    ch.current?.setOption({
      animation: false, textStyle: { fontFamily: "inherit", color: INK }, grid: { left: 8, right: 16, top: 32, bottom: 8, containLabel: true },
      tooltip: { trigger: "axis", confine: true }, ...option, xAxis: { ...merge(option.xAxis), splitLine: { show: false } }, yAxis: merge(option.yAxis),
    }, true);
  }, [option]);
  return <figure className="chart"><figcaption>{label} <Demo show={!!demo} /></figcaption><div ref={el} style={{ height }} role="img" aria-label={label} /></figure>;
}

export const KV = ({ items }: { items: [string, ReactNode][] }) => <dl className="kv">{items.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}</dl>;

export function Tabs({ tabs, value, set }: { tabs: [string, string][]; value: string; set: (v: string) => void }) {
  return <div className="tabs" role="tablist">{tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={value === k} onClick={() => set(k)}>{l}</button>)}</div>;
}
