import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import {
  BarChart3,
  BookOpen,
  CheckSquare,
  Command,
  FlaskConical,
  Link2,
  Lock,
  Map as MapIcon,
  Monitor,
  Moon,
  Mountain,
  Sun,
  Wifi,
  WifiOff,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { ReactNode } from "react";
import { useEffect } from "react";
import { NavLink, useLocation, useNavigate } from "react-router";
import { useEstado, usePares } from "@/api/queries";
import { IconButton, Kbd, Select, ToastViewport } from "@/components/ui";
import { EASE_ENTER, MOTION_DURATIONS, useReducedMotion } from "@/design/motion";
import { isEditableTarget } from "@/lib/keyboard";
import { buildMapUrl } from "@/lib/url";
import { useMapStore, type ThemePreference } from "@/stores/mapStore";
import { useSelectionStore } from "@/stores/selectionStore";
import { CommandPalette } from "./CommandPalette";
import { MethodSheetDialog } from "./MethodSheetDialog";

const NAV_ITEMS = [
  { to: "/explorar", label: "Explorar", icon: MapIcon },
  { to: "/validar", label: "Validar", icon: CheckSquare },
  { to: "/resultados", label: "Resultados", icon: BarChart3 },
  { to: "/datos", label: "Datos y método", icon: BookOpen },
] as const;

export function Shell({ children }: { children: ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const reduced = useReducedMotion();

  const { data: estado } = useEstado();
  const { data: pares } = usePares();

  const pair = useMapStore((s) => s.pair);
  const setPair = useMapStore((s) => s.setPair);
  const themePref = useMapStore((s) => s.themePref);
  const resolvedTheme = useMapStore((s) => s.resolvedTheme);
  const setThemePref = useMapStore((s) => s.setThemePref);
  const setResolvedTheme = useMapStore((s) => s.setResolvedTheme);
  const researcherMode = useMapStore((s) => s.researcherMode);
  const scenarioOverrides = useMapStore((s) => s.scenarioOverrides);
  const setMethodDialogOpen = useMapStore((s) => s.setMethodDialogOpen);
  const setCommandPaletteOpen = useMapStore((s) => s.setCommandPaletteOpen);
  const camera = useMapStore((s) => s.camera);
  const activeLayers = useMapStore((s) => s.activeLayers);
  const pushToast = useMapStore((s) => s.pushToast);
  const polygon = useSelectionStore((s) => s.polygon);

  // Sincronizar tema en <html data-theme="...">
  useEffect(() => {
    document.documentElement.dataset.theme = resolvedTheme;
  }, [resolvedTheme]);

  useEffect(() => {
    if (themePref !== "system" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(prefers-color-scheme: light)");
    const onChange = () => setResolvedTheme(mq.matches ? "light" : "dark");
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [themePref, setResolvedTheme]);

  // Atajo global Ctrl+K / ⌘K
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandPaletteOpen(true);
      } else if (e.key === "/" && !isEditableTarget(e.target) && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        setCommandPaletteOpen(true);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [setCommandPaletteOpen]);

  const pairOptions = (pares ?? []).map((p) => ({
    value: p.id,
    label: `${p.etiqueta}${p.calidad !== "confiable" ? ` (${p.calidad})` : ""}`,
  }));

  const cycleTheme = () => {
    const order: ThemePreference[] = ["dark", "light", "system"];
    const next = order[(order.indexOf(themePref) + 1) % order.length];
    setThemePref(next);
  };

  const handleCopyLink = async () => {
    const capas = Object.entries(activeLayers)
      .filter(([, on]) => on)
      .map(([k]) => k);
    const url =
      window.location.origin +
      buildMapUrl({
        par: pair,
        capas,
        cam: camera,
        sel: polygon ? `pol:${polygon.properties.id}` : undefined,
      });
    try {
      await navigator.clipboard.writeText(url);
      pushToast({ title: "Enlace a esta vista copiado", description: "Incluye cámara, par y capas.", tone: "success" });
    } catch {
      pushToast({ title: "Enlace listo", description: url, tone: "info" });
    }
  };

  const ThemeIcon = themePref === "light" ? Sun : themePref === "dark" ? Moon : Monitor;
  const themeLabel =
    themePref === "light" ? "Tema claro (Caliza)" : themePref === "dark" ? "Tema oscuro (Basalto)" : "Tema del sistema";

  const isUnofficial = researcherMode || scenarioOverrides !== null;

  return (
    <TooltipPrimitive.Provider delayDuration={200}>
      <div className="flex h-screen w-screen flex-col overflow-hidden bg-[var(--bg)] text-[var(--text-1)]">
        {/* Barra superior de 48 px (sección 8.1) */}
        <header className="z-30 flex h-12 shrink-0 items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--surface-1)] px-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => navigate("/explorar")}
              className="flex items-center gap-2 text-left hover:opacity-90 cursor-pointer"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-[var(--radius-control)] bg-[var(--accent-muted)] text-[var(--accent)] border border-[var(--accent)]/40">
                <Mountain size={16} strokeWidth={1.75} />
              </span>
              <div className="leading-tight hidden sm:block">
                <span className="text-[14px] font-semibold tracking-tight text-[var(--text-1)]">
                  Deslizamientos
                </span>
                <span className="mx-1.5 text-[var(--text-3)]">·</span>
                <span className="text-[13px] font-medium text-[var(--text-2)]">Cotacachi</span>
              </div>
            </button>

            <div className="h-5 w-px bg-[var(--border)] hidden sm:block" aria-hidden="true" />

            {pairOptions.length > 0 && (
              <div className="flex items-center gap-1.5">
                <span className="text-[12px] text-[var(--text-3)] hidden md:inline">Par:</span>
                <Select
                  ariaLabel="Selector global de par de años"
                  value={pair}
                  onChange={setPair}
                  options={pairOptions}
                  className="font-mono-tabular"
                />
              </div>
            )}

            {isUnofficial && (
              <span
                role="status"
                className="inline-flex items-center gap-1.5 rounded-[var(--radius-pill)] border border-[var(--warning)]/60 bg-[var(--warning)]/15 px-2.5 py-0.5 text-[11px] font-medium text-[var(--warning)]"
              >
                <FlaskConical size={12} strokeWidth={1.75} />
                Escenario no oficial
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            {/* Insignia del método congelado */}
            <button
              type="button"
              onClick={() => setMethodDialogOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-[var(--radius-pill)] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 py-1 text-[12px] text-[var(--text-1)] hover:border-[var(--border-strong)] cursor-pointer"
              title="Abrir ficha del método congelado y modo investigador"
            >
              <Lock
                size={13}
                strokeWidth={1.75}
                className={estado?.metodo_congelado && !isUnofficial ? "text-[var(--success)]" : "text-[var(--warning)]"}
              />
              <span className="font-mono-tabular">Método v{estado?.version ?? "2.1.0"}</span>
            </button>

            {/* Estado GEE */}
            <span
              className="hidden lg:inline-flex items-center gap-1.5 rounded-[var(--radius-pill)] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 py-1 text-[12px] text-[var(--text-2)]"
              title={
                estado?.modo_demo
                  ? "Modo demostración local sin conexión a Earth Engine"
                  : estado?.conexion_gee_ok
                    ? `Conectado a Earth Engine (${estado.proyecto_gee})`
                    : estado?.gee_error || "Sin conexión con Earth Engine"
              }
            >
              {estado?.conexion_gee_ok ? (
                <Wifi size={13} className="text-[var(--success)]" />
              ) : (
                <WifiOff size={13} className="text-[var(--danger)]" />
              )}
              <span>{estado?.modo_demo ? "Demo" : estado?.conexion_gee_ok ? "GEE OK" : "Sin GEE"}</span>
            </span>

            <IconButton
              label="Copiar enlace a esta vista"
              icon={<Link2 size={15} strokeWidth={1.5} />}
              onClick={handleCopyLink}
            />

            <IconButton
              label={themeLabel}
              icon={<ThemeIcon size={15} strokeWidth={1.5} />}
              onClick={cycleTheme}
            />

            <button
              type="button"
              onClick={() => setCommandPaletteOpen(true)}
              aria-label="Abrir paleta de comandos (Ctrl+K)"
              className="inline-flex items-center gap-2 h-8 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 text-[12px] text-[var(--text-2)] hover:border-[var(--border-strong)] hover:text-[var(--text-1)] cursor-pointer"
            >
              <Command size={13} strokeWidth={1.5} />
              <span className="hidden md:inline">Ir a…</span>
              <Kbd>Ctrl+K</Kbd>
            </button>
          </div>
        </header>

        {/* Cuerpo: riel de navegación 56 px + sección activa */}
        <div className="flex min-h-0 flex-1">
          <nav
            aria-label="Navegación principal"
            className="z-20 flex w-14 shrink-0 flex-col items-center gap-1.5 border-r border-[var(--border)] bg-[var(--surface-1)] py-3"
          >
            {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
              <TooltipPrimitive.Root key={to} delayDuration={180}>
                <TooltipPrimitive.Trigger asChild>
                  <NavLink
                    to={to}
                    aria-label={label}
                    className={({ isActive }) =>
                      `relative flex h-10 w-10 items-center justify-center rounded-[var(--radius-control)] transition-colors duration-[var(--dur-fast)] ${
                        isActive
                          ? "bg-[var(--accent-muted)] text-[var(--accent)]"
                          : "text-[var(--text-2)] hover:bg-[var(--surface-2)] hover:text-[var(--text-1)]"
                      }`
                    }
                  >
                    {({ isActive }) => (
                      <>
                        {isActive && (
                          <span
                            aria-hidden="true"
                            className="absolute left-0 top-2 bottom-2 w-0.5 rounded-r bg-[var(--accent)]"
                          />
                        )}
                        <Icon size={19} strokeWidth={1.5} />
                      </>
                    )}
                  </NavLink>
                </TooltipPrimitive.Trigger>
                <TooltipPrimitive.Portal>
                  <TooltipPrimitive.Content
                    side="right"
                    sideOffset={8}
                    className="z-50 rounded-[var(--radius-control)] border border-[var(--border-strong)] bg-[var(--surface-3)] px-2.5 py-1 text-[12px] text-[var(--text-1)] shadow-[var(--shadow-float)]"
                  >
                    {label}
                  </TooltipPrimitive.Content>
                </TooltipPrimitive.Portal>
              </TooltipPrimitive.Root>
            ))}
          </nav>

          <main className="relative min-h-0 min-w-0 flex-1 overflow-hidden">
            <AnimatePresence mode="wait">
              <motion.div
                key={location.pathname.split("/")[1] || "explorar"}
                initial={reduced ? { opacity: 0 } : { opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={reduced ? { opacity: 0 } : { opacity: 0, y: -4 }}
                transition={{ duration: reduced ? 0.12 : MOTION_DURATIONS.base, ease: EASE_ENTER }}
                className="h-full w-full"
              >
                {children}
              </motion.div>
            </AnimatePresence>
          </main>
        </div>

        <MethodSheetDialog />
        <CommandPalette />
        <ToastViewport />
      </div>
    </TooltipPrimitive.Provider>
  );
}
