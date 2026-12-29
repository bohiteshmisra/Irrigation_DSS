import { useTranslation } from "react-i18next";
import { Card, State, Table, useApi } from "../core";

export default function MyOutlet() {
  const { t } = useTranslation(); const q = useApi("/allocation/my-outlet");
  return <State q={q}>{(d) => <Card title={`${t("rosterFor")}: ${d.outlet}`} demo={d.is_synthetic}><Table rows={d.roster} cols={[{ k: "date", h: t("date") }, { k: "open", h: t("status"), r: (r) => <span className={"tag " + (r.open ? "good" : "off")}>{r.open ? "● " + t("supplyOn") : "○ " + t("supplyOff")}</span> }]} /></Card>}</State>;
}
