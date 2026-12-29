import { Component, lazy, type ReactNode, Suspense, useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { type Any, api, ApiError, Ctx, type Me, type Meta, useApi, useName } from "./core";
import Login from "./pages/Login";

const P = {
  overview: lazy(() => import("./pages/Overview")), canals: lazy(() => import("./pages/Canals")), water: lazy(() => import("./pages/Water")),
  land: lazy(() => import("./pages/Land")), crops: lazy(() => import("./pages/Crops")), allocation: lazy(() => import("./pages/Allocation")),
  scada: lazy(() => import("./pages/Scada")), assets: lazy(() => import("./pages/Assets")), kpis: lazy(() => import("./pages/Kpis")),
  alerts: lazy(() => import("./pages/Alerts")), assistant: lazy(() => import("./pages/Assistant")), field: lazy(() => import("./pages/Field")),
  imports: lazy(() => import("./pages/Imports")), models: lazy(() => import("./pages/Models")), admin: lazy(() => import("./pages/Admin")), myoutlet: lazy(() => import("./pages/MyOutlet")),
};
const NEEDS: Record<keyof typeof P, string> = { overview: "view", canals: "view", water: "view", land: "land.view", crops: "view", allocation: "view", scada: "scada.view", assets: "view", kpis: "view", alerts: "view", assistant: "view", field: "inspect.write", imports: "import", models: "view", admin: "admin", myoutlet: "wua" };

class Boundary extends Component<{ children: ReactNode; label: string }, { e?: Error }> {
  state: { e?: Error } = {};
  static getDerivedStateFromError(e: Error) { return { e }; }
  render() { return this.state.e ? <p className="msg bad">{this.props.label}: {this.state.e.message}</p> : this.props.children; }
}

function Shell({ me, meta, out }: { me: Me; meta: Meta; out: () => void }) {
  const { t, i18n } = useTranslation(); const nm = useName();
  const pages = (Object.keys(P) as (keyof typeof P)[]).filter((k) => me.perms.includes(NEEDS[k]) && (k !== "assistant" || meta.assistant));
  const read = () => location.hash.slice(2).split("/")[0] as keyof typeof P;
  const [page, setPage] = useState(read()); const [menu, setMenu] = useState(false);
  useEffect(() => { const f = () => { setPage(read()); setMenu(false); }; addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  const cur = pages.includes(page) ? page : pages[0]; const View = P[cur];
  const al = useApi(me.perms.includes("view") ? "/alerts?limit=1" : null);
  return <>
    <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>{t("skip")}</a>
    <header className="top">
      <button className="burger" aria-expanded={menu} onClick={() => setMenu(!menu)}>☰ {t("menu")}</button>
      <img src="/logo.svg" alt="" /><div><strong>{t("app")}</strong><small>{t("dept")}</small></div><span className="sp" />
      <div className="who">{me.full_name}<br /><small>{t(me.role)} · {nm(me.unit)}</small></div>
      <button lang={i18n.language === "hi" ? "en" : "hi"} onClick={() => i18n.changeLanguage(i18n.language === "hi" ? "en" : "hi")}>{i18n.language === "hi" ? "English" : "हिंदी"}</button>
      <button onClick={async () => { await api("/auth/logout", {}).catch(() => undefined); out(); }}>{t("signout")}</button>
    </header>
    {(meta.demo_data || !meta.mfa_enforced) && <div className="demobar" role="note">{[meta.demo_data && t("demoLong"), !meta.mfa_enforced && t("mfaOff")].filter(Boolean).join(" · ")}</div>}
    <div className="shell">
      <nav className={menu ? "show" : ""} aria-label={t("menu")}>{pages.map((k) => <a key={k} href={"#/" + k} aria-current={k === cur ? "page" : undefined}>{t(k)}{k === "alerts" && al.data?.total ? <b>{al.data.total}</b> : null}</a>)}</nav>
      <main id="main" tabIndex={-1}><h1>{t(cur)}</h1><Boundary key={cur} label={t("failedLoad")}><Suspense fallback={<p>{t("loading")}</p>}><View /></Suspense></Boundary></main>
    </div>
  </>;
}

export default function App() {
  const { t } = useTranslation();
  const [s, set] = useState<{ me?: Me; meta?: Meta; ready?: boolean }>({});
  const load = useCallback(async () => {
    try {
      const me = await api<Me>("/auth/me");
      const meta = me.pending ? undefined : await api<Meta>("/meta");
      if (meta) try { localStorage.setItem("idss-me", JSON.stringify({ me, meta })); } catch { /* ignore */ }
      set({ me, meta, ready: true });
    } catch (e: Any) {
      // offline: field staff can still open the inspection form with their last known profile
      let last: Any = null;
      if (!(e instanceof ApiError)) try { last = JSON.parse(localStorage.getItem("idss-me") || "null"); } catch { /* ignore */ }
      set(last ? { ...last, ready: true } : { ready: true });
    }
  }, []);
  const out = useCallback(() => { try { localStorage.removeItem("idss-me"); } catch { /* ignore */ } set({ ready: true }); }, []);
  useEffect(() => { load(); addEventListener("idss-signed-out", out); return () => removeEventListener("idss-signed-out", out); }, []);
  if (!s.ready) return <p style={{ padding: 20 }}>{t("loading")}</p>;
  if (!s.me || !s.meta) return <Login me={s.me} done={load} out={out} />;
  return <Ctx.Provider value={{ me: s.me, meta: s.meta }}><Shell me={s.me} meta={s.meta} out={out} /></Ctx.Provider>;
}
