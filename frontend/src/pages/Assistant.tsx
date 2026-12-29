import { useState } from "react";
import { useTranslation } from "react-i18next";
import { type Any, api, Card, fmt, Table, useApi, useMe, when } from "../core";

export default function Assistant() {
  const { t, i18n } = useTranslation(); const { meta } = useMe(); const ex = useApi("/assistant/examples"); const [q, setQ] = useState(""); const [log, setLog] = useState<Any[]>([]); const [busy, setBusy] = useState(false); const l = i18n.language;
  const ask = async (x: string) => { if (x.trim().length < 3) return; setBusy(true); const a = await api("/assistant/ask", { question: x }).catch((e) => ({ answer_en: e.message, answer_hi: e.message, records: [] })); setLog((g) => [{ q: x, a }, ...g]); setQ(""); setBusy(false); };
  return <><p className="msg info">{t("askNote")}</p><Card><form className="row" onSubmit={(e) => { e.preventDefault(); ask(q); }}><input style={{ flex: 1, minWidth: 220 }} value={q} maxLength={500} onChange={(e) => setQ(e.target.value)} placeholder={t("askHint")} aria-label={t("askHint")} /><button className="primary" disabled={busy}>{t("ask")}</button></form>
    <div className="row" style={{ marginTop: 10 }}>{(ex.data?.[l] ?? []).map((x: string) => <button key={x} disabled={busy} onClick={() => ask(x)}>{x}</button>)}</div></Card>
    <div aria-live="polite">{log.map(({ q: qq, a }, i) => <Card key={log.length - i} title={qq} demo={meta.demo_data && a.records.length > 0}><p><b>{a["answer_" + l]}</b></p>{a.records.length > 0 && <Table max={320} caption={`${t("records")}: ${a.source}`} rows={a.records} cols={Object.keys(a.records[0]).map((k) => ({ k, h: k.replace(/_/g, " "), r: (x: Any) => fmt(x[k], 3) }))} />}{a.as_of && <p className="muted">{t("asOf")}: {when(a.as_of)}{a.scope_en ? ` · ${a["scope_" + l]}` : ""}</p>}</Card>)}</div></>;
}
