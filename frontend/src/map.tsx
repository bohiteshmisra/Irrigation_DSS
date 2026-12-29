import "maplibre-gl/dist/maplibre-gl.css";
import * as maplibregl from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { type Any, api, Demo, isoToday, useMe } from "./core";

maplibregl.setWorkerUrl(workerUrl); // served from this site, so no outside script is needed

// Each status has its own colour, width and dash, so it can be read without colour.
export const REACH_STYLE: Record<string, { color: string; width: number; dash?: number[] }> = {
  ok: { color: "#0b6bbf", width: 3 },
  short: { color: "#b26a00", width: 4, dash: [4, 1.5] },
  tail_short: { color: "#c62828", width: 5, dash: [1.5, 1] },
  breach: { color: "#7b1fa2", width: 7 },
  silted: { color: "#6d4c41", width: 5, dash: [3, 1, 1, 1] },
  closed: { color: "#5f6b76", width: 3, dash: [1, 2] },
  no_data: { color: "#9aa5ae", width: 2, dash: [1, 1] },
};
const POINTS: Record<string, [string, number]> = { outlets: ["#00796b", 4], structures: ["#37474f", 5], wells: ["#5e35b1", 5], sites: ["#ad1457", 6] };
export const SEQ = ["#e8f1fb", "#b9d5f3", "#86b6ea", "#4f93dc", "#1f6cc0", "#0d4a8f"];
export const DIV = ["#1f6cc0", "#86b6ea", "#eceff1", "#f3b48c", "#c8501a"];
const ramp = (stops: string[], lo: number, hi: number) => stops.flatMap((c, i) => [lo + ((hi - lo) * i) / (stops.length - 1), c]);

export interface MapProps {
  reaches?: Any[]; layers: string[]; on?: string[]; selected?: number | null; trace?: number[]; onReach?: (id: number) => void;
  surface?: Any; height?: number | string; popup?: (layer: string, p: Any) => string;
}
export function MapView({ reaches, layers, on = [], selected, trace, onReach, surface, height = 460, popup }: MapProps) {
  const { t, i18n } = useTranslation(); const { me, meta } = useMe();
  const el = useRef<HTMLDivElement>(null); const map = useRef<maplibregl.Map | null>(null);
  const [ready, setReady] = useState(false); const [fail, setFail] = useState("");
  const [vis, setVis] = useState<Record<string, boolean>>(() => Object.fromEntries(layers.map((l) => [l, on.includes(l)])));
  const cb = useRef({ onReach, popup }); cb.current = { onReach, popup };
  const usable = layers.filter((l) => l !== "parcels" || me.perms.includes("land.view"));

  useEffect(() => {
    let m: maplibregl.Map | null = null; let dead = false;
    api("/canals/extent").then(({ bounds }) => {
      if (dead) return;
      try {
        m = new maplibregl.Map({
          container: el.current!, attributionControl: false, ...(bounds ? { bounds, fitBoundsOptions: { padding: 30 } } : { center: [80.9, 26.8] as [number, number], zoom: 5.5 }),
          style: { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#f4f6f3" } }] },
        });
      } catch { setFail("WebGL"); return; }
      map.current = m;
      m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
      m.addControl(new maplibregl.ScaleControl({}), "bottom-left");
      m.on("load", () => {
        const M = m!;
        if (meta.basemap_url) { M.addSource("base", { type: "raster", tiles: [meta.basemap_url], tileSize: 256 }); M.addLayer({ id: "base", type: "raster", source: "base" }); }
        M.addSource("surface", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
        M.addLayer({ id: "surface", type: "fill", source: "surface", paint: { "fill-opacity": 0.75, "fill-color": "#ccc", "fill-antialias": false } });
        for (const l of ["parcels", "commands", "reaches", "outlets", "structures", "wells", "sites"].filter((x) => usable.includes(x) || x === "reaches"))
          M.addSource(l, { type: "vector", tiles: [`${location.origin}/api/canals/tiles/${l}/{z}/{x}/{y}.mvt`], maxzoom: 15 });
        if (usable.includes("parcels")) M.addLayer({ id: "parcels", type: "line", source: "parcels", "source-layer": "parcels", paint: { "line-color": "#8d6e63", "line-width": 0.7 } });
        if (usable.includes("commands")) M.addLayer({ id: "commands", type: "fill", source: "commands", "source-layer": "commands", paint: { "fill-color": "#7cb342", "fill-opacity": 0.13, "fill-outline-color": "#558b2f" } });
        M.addLayer({ id: "sel", type: "line", source: "reaches", "source-layer": "reaches", filter: ["==", ["get", "id"], -1], layout: { "line-cap": "round" }, paint: { "line-color": "#ffd54f", "line-width": 13 } });
        for (const [k, s] of Object.entries(REACH_STYLE))
          M.addLayer({ id: "r-" + k, type: "line", source: "reaches", "source-layer": "reaches", filter: ["==", ["get", "id"], -1], paint: { "line-color": s.color, "line-width": s.width, ...(s.dash ? { "line-dasharray": s.dash } : {}) } });
        M.addLayer({ id: "hit", type: "line", source: "reaches", "source-layer": "reaches", paint: { "line-width": 16, "line-opacity": 0 } });
        for (const l of usable.filter((x) => POINTS[x]))
          M.addLayer({ id: l, type: "circle", source: l, "source-layer": l, paint: { "circle-color": POINTS[l][0], "circle-radius": POINTS[l][1], "circle-stroke-color": "#fff", "circle-stroke-width": 1.5 } });
        const show = (id: string, name: string) => {
          M.on("mouseenter", id, () => { M.getCanvas().style.cursor = "pointer"; });
          M.on("mouseleave", id, () => { M.getCanvas().style.cursor = ""; });
          M.on("click", id, (e: Any) => {
            const p = e.features?.[0]?.properties; if (!p) return;
            if (name === "reaches") cb.current.onReach?.(p.id);
            const box = document.createElement("div");
            box.textContent = cb.current.popup?.(name, p) ?? [p.code ?? p.khasra_no, p.name, p.kind?.replace(/_/g, " ")].filter(Boolean).join(" · ");
            new maplibregl.Popup({ closeButton: false }).setLngLat(e.lngLat).setDOMContent(box).addTo(M);
          });
        };
        show("hit", "reaches");
        for (const l of usable.filter((x) => POINTS[x])) show(l, l);
        setReady(true);
      });
    }).catch((e) => setFail(e.message));
    return () => { dead = true; m?.remove(); map.current = null; };
  }, []);

  useEffect(() => {
    const m = map.current; if (!ready || !m || !reaches) return;
    for (const k of Object.keys(REACH_STYLE)) m.setFilter("r-" + k, ["in", ["get", "id"], ["literal", reaches.filter((r) => r.state === k).map((r) => r.id)]]);
  }, [ready, reaches]);
  useEffect(() => {
    if (ready) map.current?.setFilter("sel", ["in", ["get", "id"], ["literal", [...(trace ?? []), ...(selected ? [selected] : [])]]]);
  }, [ready, selected, trace]);
  useEffect(() => {
    if (ready) for (const l of usable) for (const id of l === "reaches" ? Object.keys(REACH_STYLE).map((k) => "r-" + k) : [l])
      if (map.current?.getLayer(id)) map.current.setLayoutProperty(id, "visibility", vis[l] ? "visible" : "none");
  }, [ready, vis]);
  const div = surface?.kind === "change";
  const vals: number[] = surface ? surface.geojson.features.map((f: Any) => f.properties.v) : [];
  const lim = div ? Math.max(0.1, ...vals.map(Math.abs)) : 0;
  const lo = div ? -lim : Math.min(...vals), hi = div ? lim : Math.max(...vals);
  useEffect(() => {
    const m = map.current; if (!ready || !m) return;
    (m.getSource("surface") as maplibregl.GeoJSONSource).setData(surface?.geojson ?? { type: "FeatureCollection", features: [] });
    if (vals.length) m.setPaintProperty("surface", "fill-color", ["interpolate", ["linear"], ["get", "v"], ...ramp(div ? DIV : SEQ, lo, hi === lo ? lo + 0.1 : hi)] as Any);
  }, [ready, surface]);

  const used = reaches ? Object.keys(REACH_STYLE).filter((k) => reaches.some((r) => r.state === k)) : [];
  return (
    <div className="map" style={{ height }}>
      {fail ? <p className="msg bad">{t("failedLoad")}: {fail}</p> : <div ref={el} className="mapbox" role="application" aria-label={t("canals")} />}
      <details className="legend" open={window.innerWidth > 700}>
        <summary>{t("legend")} · {t("layers")}</summary>
        {vis.reaches !== false && used.map((k) => { const s = REACH_STYLE[k]; return (
          <div key={k}><svg width="34" height="10" aria-hidden><line x1="0" y1="5" x2="34" y2="5" stroke={s.color} strokeWidth={s.width} strokeDasharray={s.dash?.map((d) => d * s.width).join(" ")} /></svg> {t(k)}</div>); })}
        {vals.length > 0 && <div className="ramp"><div style={{ background: `linear-gradient(90deg, ${(div ? DIV : SEQ).join(",")})` }} /><span>{lo.toFixed(1)}</span><span>{div ? t("change") : ""} m</span><span>{hi.toFixed(1)}</span></div>}
        {usable.map((l) => <label key={l}><input type="checkbox" checked={!!vis[l]} onChange={(e) => setVis({ ...vis, [l]: e.target.checked })} />
          {POINTS[l] && <i style={{ background: POINTS[l][0] }} />}{t(l === "reaches" ? "canals" : l)}</label>)}
      </details>
      <div className="attr">{t("mapSource")} · {isoToday()} <Demo show={meta.demo_data} />{i18n.language === "" && null}</div>
    </div>
  );
}
