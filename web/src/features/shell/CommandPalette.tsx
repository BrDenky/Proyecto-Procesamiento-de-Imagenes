import * as DialogPrimitive from "@radix-ui/react-dialog";
import {
  AlertCircle,
  Calendar,
  CheckSquare,
  Compass,
  Layers,
  MapPin,
  Search,
  Sparkles,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useCampanas, useEventos, usePares, useParroquias, useZonas } from "@/api/queries";
import { Kbd } from "@/components/ui";
import { formatWgs84, parseCoordinateInput } from "@/lib/coords";
import { useMapStore } from "@/stores/mapStore";
import { useSelectionStore } from "@/stores/selectionStore";

interface PaletteAction {
  id: string;
  group: string;
  label: string;
  hint?: string;
  icon: "coord" | "place" | "event" | "pair" | "layer" | "validation" | "action";
  run: () => void;
}

export function CommandPalette() {
  const open = useMapStore((s) => s.commandPaletteOpen);
  const setOpen = useMapStore((s) => s.setCommandPaletteOpen);
  const setPair = useMapStore((s) => s.setPair);
  const flyTo = useMapStore((s) => s.flyTo);
  const setLayerVisible = useMapStore((s) => s.setLayerVisible);
  const is3D = useMapStore((s) => s.is3D);
  const setIs3D = useMapStore((s) => s.setIs3D);
  const setThemePref = useMapStore((s) => s.setThemePref);
  const resolvedTheme = useMapStore((s) => s.resolvedTheme);

  const selectPoint = useSelectionStore((s) => s.selectPoint);
  const selectArea = useSelectionStore((s) => s.selectArea);
  const selectEvent = useSelectionStore((s) => s.selectEvent);

  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    const id = window.requestAnimationFrame(() => inputRef.current?.focus());
    return () => window.cancelAnimationFrame(id);
  }, [open]);

  const { data: pares } = usePares();
  const { data: parroquias } = useParroquias();
  const { data: zonas } = useZonas();
  const { data: eventos } = useEventos();
  const { data: campanas } = useCampanas();

  const actions = useMemo<PaletteAction[]>(() => {
    const q = query.trim();
    const list: PaletteAction[] = [];

    // 1. Coordenadas directas (WGS84 o UTM 17N)
    const parsed = parseCoordinateInput(q);
    if (parsed) {
      list.push({
        id: "go-coord",
        group: "Coordenadas",
        label: `Ir a ${formatWgs84(parsed.lat, parsed.lon)}`,
        hint: parsed.format === "utm17n" ? "Convertido desde UTM 17N" : "WGS84",
        icon: "coord",
        run: () => {
          navigate("/explorar");
          flyTo({ lat: parsed.lat, lon: parsed.lon, zoom: 14.5 });
          selectPoint(parsed.lat, parsed.lon);
        },
      });
    }

    // 2. Ir a un punto de validación por ID (zb-049, 2019_2020-0012, confirmacion...)
    if (/^(zb-\d+|20\d{2}_\d{4}-\d+|confirmacion|ep)/i.test(q)) {
      const targetCamp = q.toLowerCase().startsWith("zb-") ? "zonas_b2_b2z" : "muestra_2019_2020";
      list.push({
        id: `val-pt-${q}`,
        group: "Validación",
        label: `Abrir punto ${q} en el etiquetador`,
        hint: targetCamp,
        icon: "validation",
        run: () => navigate(`/validar/${targetCamp}?punto=${encodeURIComponent(q)}`),
      });
    }

    const ql = q.toLowerCase();

    // 3. Parroquias
    for (const p of parroquias ?? []) {
      if (!ql || p.nombre.toLowerCase().includes(ql)) {
        list.push({
          id: `parroquia-${p.id}`,
          group: "Parroquias",
          label: p.nombre,
          hint: `${p.n_eventos_sngr} eventos SNGR · usar como área`,
          icon: "place",
          run: () => {
            navigate("/explorar");
            flyTo({ lat: p.lat, lon: p.lon, zoom: 12.6 });
            selectArea(p.geometria, `Parroquia ${p.nombre}`);
          },
        });
      }
    }

    // 4. Zonas ZE
    for (const feat of zonas?.geojson?.features ?? []) {
      const props = (feat.properties ?? {}) as Record<string, unknown>;
      const zName = String(props.nombre ?? `Zona ${props.zona ?? ""}`);
      if (!ql || zName.toLowerCase().includes(ql) || `zona ${props.zona}`.includes(ql)) {
        list.push({
          id: `zona-${props.zona}`,
          group: "Zonas físicas ZE",
          label: `Zona ${props.zona} · ${zName}`,
          hint: "Usar como área de análisis",
          icon: "place",
          run: () => {
            navigate("/explorar");
            setLayerVisible("zonas", true);
            selectArea(feat.geometry, `Zona ${props.zona} · ${zName}`);
          },
        });
      }
    }

    // 5. Eventos SNGR / conocidos / lluvia
    for (const ev of (eventos ?? []).slice(0, ql ? 120 : 8)) {
      if (!ql || ev.nombre.toLowerCase().includes(ql) || ev.fecha.includes(ql) || ev.id.toLowerCase().includes(ql)) {
        list.push({
          id: `ev-${ev.id}`,
          group: "Eventos",
          label: ev.nombre,
          hint: ev.fecha,
          icon: "event",
          run: () => {
            navigate("/explorar");
            flyTo({ lat: ev.lat, lon: ev.lon, zoom: 14 });
            selectEvent(ev);
          },
        });
      }
    }

    // 6. Cambiar par
    for (const p of pares ?? []) {
      if (!ql || p.etiqueta.includes(ql) || p.id.includes(ql)) {
        list.push({
          id: `pair-${p.id}`,
          group: "Pares de años",
          label: `Cambiar al par ${p.etiqueta}`,
          hint: p.calidad,
          icon: "pair",
          run: () => setPair(p.id),
        });
      }
    }

    // 7. Campañas de validación
    for (const c of campanas ?? []) {
      if (!ql || c.nombre.toLowerCase().includes(ql) || c.id.includes(ql)) {
        list.push({
          id: `camp-${c.id}`,
          group: "Validación",
          label: `Validar: ${c.nombre}`,
          hint: `${c.etiquetados}/${c.total}`,
          icon: "validation",
          run: () => navigate(`/validar/${c.id}`),
        });
      }
    }

    // 8. Acciones rápidas
    const quick: PaletteAction[] = [
      {
        id: "toggle-3d",
        group: "Acciones",
        label: is3D ? "Cambiar mapa a vista 2D" : "Cambiar mapa a relieve 3D",
        icon: "action",
        run: () => {
          navigate("/explorar");
          setIs3D(!is3D);
        },
      },
      {
        id: "toggle-theme",
        group: "Acciones",
        label: resolvedTheme === "dark" ? "Cambiar a tema claro (Caliza)" : "Cambiar a tema oscuro (Basalto)",
        icon: "action",
        run: () => setThemePref(resolvedTheme === "dark" ? "light" : "dark"),
      },
      {
        id: "show-dndvi",
        group: "Capas",
        label: "Activar capa ΔNDVI en el mapa",
        icon: "layer",
        run: () => {
          navigate("/explorar");
          setLayerVisible("dndvi", true);
        },
      },
      {
        id: "show-zones",
        group: "Capas",
        label: "Activar capa de Zonas ZE",
        icon: "layer",
        run: () => {
          navigate("/explorar");
          setLayerVisible("zonas", true);
        },
      },
    ];
    for (const a of quick) {
      if (!ql || a.label.toLowerCase().includes(ql)) list.push(a);
    }

    return list.slice(0, 18);
  }, [
    query,
    parroquias,
    zonas,
    eventos,
    pares,
    campanas,
    is3D,
    resolvedTheme,
    navigate,
    flyTo,
    selectPoint,
    selectArea,
    selectEvent,
    setPair,
    setLayerVisible,
    setIs3D,
    setThemePref,
  ]);

  const execute = (action: PaletteAction | undefined) => {
    if (!action) return;
    setOpen(false);
    setQuery("");
    action.run();
  };

  const renderIcon = (kind: PaletteAction["icon"]) => {
    switch (kind) {
      case "coord":
        return <Compass size={14} className="text-[var(--accent)]" />;
      case "place":
        return <MapPin size={14} className="text-[var(--success)]" />;
      case "event":
        return <AlertCircle size={14} className="text-[var(--warning)]" />;
      case "pair":
        return <Calendar size={14} className="text-[var(--info)]" />;
      case "layer":
        return <Layers size={14} className="text-[var(--accent)]" />;
      case "validation":
        return <CheckSquare size={14} className="text-[var(--success)]" />;
      default:
        return <Sparkles size={14} className="text-[var(--text-2)]" />;
    }
  };

  return (
    <DialogPrimitive.Root open={open} onOpenChange={setOpen}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-[2px]" />
        <DialogPrimitive.Content
          aria-label="Paleta de comandos"
          className="fixed left-1/2 top-[16%] z-50 w-[92vw] max-w-xl -translate-x-1/2 overflow-hidden rounded-[var(--radius-panel)] border border-[var(--border-strong)] bg-[var(--surface-1)] shadow-[var(--shadow-float)]"
        >
          <DialogPrimitive.Title className="sr-only">Paleta de comandos</DialogPrimitive.Title>
          <div className="flex items-center gap-2.5 border-b border-[var(--border)] px-3.5 py-2.5">
            <Search size={16} className="text-[var(--text-3)]" />
            <input
              ref={inputRef}
              type="text"
              aria-label="Buscar coordenadas, lugares, eventos o acciones"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setActiveIdx(0);
              }}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown") {
                  e.preventDefault();
                  setActiveIdx((i) => Math.min(actions.length - 1, i + 1));
                } else if (e.key === "ArrowUp") {
                  e.preventDefault();
                  setActiveIdx((i) => Math.max(0, i - 1));
                } else if (e.key === "Enter") {
                  e.preventDefault();
                  execute(actions[activeIdx]);
                }
              }}
              placeholder="Coordenadas (0.3517, -78.7002 o UTM 755940, 38890), parroquia, evento, zb-049…"
              className="flex-1 bg-transparent text-[14px] text-[var(--text-1)] placeholder:text-[var(--text-3)] outline-none"
            />
            <Kbd>Esc</Kbd>
          </div>

          <div className="max-h-80 overflow-y-auto p-1.5">
            {actions.length === 0 ? (
              <p className="px-3 py-6 text-center text-[13px] text-[var(--text-3)]">
                Sin coincidencias. Pruebe con coordenadas, el nombre de una parroquia o un ID de evento.
              </p>
            ) : (
              actions.map((a, idx) => (
                <button
                  key={a.id}
                  type="button"
                  onMouseEnter={() => setActiveIdx(idx)}
                  onClick={() => execute(a)}
                  className={`flex w-full items-center justify-between gap-3 rounded-[var(--radius-control)] px-3 py-2 text-left text-[13px] cursor-pointer ${
                    idx === activeIdx
                      ? "bg-[var(--accent-muted)] text-[var(--text-1)]"
                      : "text-[var(--text-2)] hover:bg-[var(--surface-2)]"
                  }`}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    {renderIcon(a.icon)}
                    <span className="truncate font-medium text-[var(--text-1)]">{a.label}</span>
                  </span>
                  <span className="shrink-0 text-[11px] text-[var(--text-3)]">
                    {a.hint ? `${a.group} · ${a.hint}` : a.group}
                  </span>
                </button>
              ))
            )}
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
