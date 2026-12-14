import * as Collapsible from "@radix-ui/react-collapsible";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import * as SliderPrimitive from "@radix-ui/react-slider";
import * as SwitchPrimitive from "@radix-ui/react-switch";
import * as TabsPrimitive from "@radix-ui/react-tabs";
import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { AlertTriangle, ChevronDown, Inbox, RefreshCw, Search, X } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useMemo, useState } from "react";
import { useMapStore } from "@/stores/mapStore";

/* --- Button --- */

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  leftIcon?: ReactNode;
}

const VARIANT_CLS: Record<ButtonVariant, string> = {
  primary:
    "bg-[var(--accent)] text-[var(--accent-fg)] border border-transparent hover:bg-[var(--accent-hover)] font-medium",
  secondary:
    "bg-[var(--surface-2)] text-[var(--text-1)] border border-[var(--border)] hover:bg-[var(--surface-3)] hover:border-[var(--border-strong)]",
  ghost:
    "bg-transparent text-[var(--text-2)] border border-transparent hover:bg-[var(--surface-2)] hover:text-[var(--text-1)]",
  danger:
    "bg-[var(--danger)] text-white border border-transparent hover:opacity-90 font-medium",
};

const SIZE_CLS: Record<ButtonSize, string> = {
  sm: "h-7 px-2.5 text-[12px] gap-1.5",
  md: "h-8 px-3 text-[13px] gap-2",
  lg: "h-10 px-4 text-[14px] gap-2",
};

export function Button({
  variant = "secondary",
  size = "md",
  leftIcon,
  className = "",
  children,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      className={`inline-flex items-center justify-center rounded-[var(--radius-control)] transition-colors duration-[var(--dur-instant)] disabled:opacity-45 disabled:pointer-events-none cursor-pointer select-none ${VARIANT_CLS[variant]} ${SIZE_CLS[size]} ${className}`}
      {...rest}
    >
      {leftIcon}
      {children}
    </button>
  );
}

/* --- Kbd --- */

export function Kbd({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      className={`inline-flex items-center justify-center px-1.5 py-0.5 text-[11px] leading-none font-mono-tabular rounded border border-[var(--border-strong)] bg-[var(--surface-3)] text-[var(--text-2)] ${className}`}
    >
      {children}
    </kbd>
  );
}

/* --- IconButton con Tooltip y atajo --- */

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  shortcut?: string;
  active?: boolean;
  icon: ReactNode;
}

export function IconButton({
  label,
  shortcut,
  active = false,
  icon,
  className = "",
  ...rest
}: IconButtonProps) {
  return (
    <TooltipPrimitive.Root delayDuration={220}>
      <TooltipPrimitive.Trigger asChild>
        <button
          type="button"
          aria-label={shortcut ? `${label} (${shortcut})` : label}
          aria-pressed={active || undefined}
          className={`inline-flex items-center justify-center w-8 h-8 rounded-[var(--radius-control)] border transition-colors duration-[var(--dur-instant)] cursor-pointer ${
            active
              ? "bg-[var(--accent-muted)] border-[var(--accent)] text-[var(--accent)]"
              : "bg-transparent border-transparent text-[var(--text-2)] hover:bg-[var(--surface-2)] hover:text-[var(--text-1)]"
          } disabled:opacity-40 disabled:pointer-events-none ${className}`}
          {...rest}
        >
          {icon}
        </button>
      </TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content
          sideOffset={6}
          className="z-50 flex items-center gap-2 rounded-[var(--radius-control)] border border-[var(--border-strong)] bg-[var(--surface-3)] px-2.5 py-1.5 text-[12px] text-[var(--text-1)] shadow-[var(--shadow-float)]"
        >
          <span>{label}</span>
          {shortcut && <Kbd>{shortcut}</Kbd>}
        </TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  );
}

/* --- Panel plegable --- */

export function Panel({
  title,
  badge,
  defaultOpen = true,
  actions,
  children,
  className = "",
}: {
  title: string;
  badge?: ReactNode;
  defaultOpen?: boolean;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <Collapsible.Root
      open={open}
      onOpenChange={setOpen}
      className={`rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] ${className}`}
    >
      <div className="flex items-center justify-between gap-2 px-3 py-2.5">
        <Collapsible.Trigger className="flex flex-1 items-center gap-2 text-left text-[13px] font-semibold text-[var(--text-1)] cursor-pointer">
          <ChevronDown
            size={15}
            strokeWidth={1.5}
            className={`text-[var(--text-3)] transition-transform duration-[var(--dur-fast)] ${open ? "" : "-rotate-90"}`}
          />
          <span>{title}</span>
          {badge}
        </Collapsible.Trigger>
        {actions}
      </div>
      <Collapsible.Content className="border-t border-[var(--border)] px-3 py-2.5">
        {children}
      </Collapsible.Content>
    </Collapsible.Root>
  );
}

/* --- SegmentedControl --- */

export function SegmentedControl<T extends string>({
  value,
  onChange,
  options,
  ariaLabel,
  size = "sm",
}: {
  value: T;
  onChange: (val: T) => void;
  options: Array<{ value: T; label: string; disabled?: boolean }>;
  ariaLabel: string;
  size?: "sm" | "md";
}) {
  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      className="inline-flex items-center rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-0.5"
    >
      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.value}
            type="button"
            role="radio"
            aria-checked={active}
            disabled={opt.disabled}
            onClick={() => onChange(opt.value)}
            className={`rounded-[5px] transition-colors duration-[var(--dur-instant)] cursor-pointer disabled:opacity-40 ${
              size === "sm" ? "px-2.5 py-1 text-[12px]" : "px-3 py-1.5 text-[13px]"
            } ${
              active
                ? "bg-[var(--surface-3)] text-[var(--text-1)] font-medium border border-[var(--border-strong)]"
                : "text-[var(--text-2)] hover:text-[var(--text-1)] border border-transparent"
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

/* --- Switch --- */

export function Switch({
  checked,
  onCheckedChange,
  label,
  id,
  disabled,
}: {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  label?: string;
  id?: string;
  disabled?: boolean;
}) {
  return (
    <div className="inline-flex items-center gap-2">
      <SwitchPrimitive.Root
        id={id}
        checked={checked}
        disabled={disabled}
        onCheckedChange={onCheckedChange}
        aria-label={label}
        className={`relative h-6 w-10 shrink-0 rounded-full border transition-colors duration-[var(--dur-fast)] cursor-pointer disabled:opacity-40 ${
          checked
            ? "bg-[var(--accent)] border-[var(--accent)]"
            : "bg-[var(--surface-3)] border-[var(--border-strong)]"
        }`}
      >
        <SwitchPrimitive.Thumb
          className={`block h-4 w-4 rounded-full bg-white transition-transform duration-[var(--dur-fast)] ${
            checked ? "translate-x-[20px]" : "translate-x-[2px]"
          }`}
        />
      </SwitchPrimitive.Root>
      {label && (
        <label htmlFor={id} className="text-[13px] text-[var(--text-2)] cursor-pointer select-none">
          {label}
        </label>
      )}
    </div>
  );
}

/* --- Slider --- */

export function Slider({
  value,
  onValueChange,
  min = 0,
  max = 100,
  step = 1,
  ariaLabel,
  className = "",
}: {
  value: number[];
  onValueChange: (val: number[]) => void;
  min?: number;
  max?: number;
  step?: number;
  ariaLabel: string;
  className?: string;
}) {
  return (
    <SliderPrimitive.Root
      value={value}
      onValueChange={onValueChange}
      min={min}
      max={max}
      step={step}
      aria-label={ariaLabel}
      className={`relative flex h-6 w-full touch-none select-none items-center ${className}`}
    >
      <SliderPrimitive.Track className="relative h-1.5 w-full grow overflow-hidden rounded-full bg-[var(--surface-3)]">
        <SliderPrimitive.Range className="absolute h-full bg-[var(--accent)]" />
      </SliderPrimitive.Track>
      {value.map((_, i) => (
        <SliderPrimitive.Thumb
          key={i}
          aria-label={ariaLabel}
          className="group flex h-6 w-6 items-center justify-center rounded-full cursor-pointer"
        >
          <span
            aria-hidden="true"
            className="block h-3.5 w-3.5 rounded-full border-2 border-[var(--accent)] bg-[var(--surface-1)] transition-transform group-hover:scale-110"
          />
        </SliderPrimitive.Thumb>
      ))}
    </SliderPrimitive.Root>
  );
}

/* --- Select (nativo accesible estilizado con tokens) --- */

export function Select<T extends string>({
  value,
  onChange,
  options,
  ariaLabel,
  className = "",
}: {
  value: T;
  onChange: (val: T) => void;
  options: Array<{ value: T; label: string }>;
  ariaLabel: string;
  className?: string;
}) {
  return (
    <select
      aria-label={ariaLabel}
      value={value}
      onChange={(e) => onChange(e.target.value as T)}
      className={`h-8 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 text-[13px] text-[var(--text-1)] hover:border-[var(--border-strong)] cursor-pointer ${className}`}
    >
      {options.map((o) => (
        <option key={o.value} value={o.value} className="bg-[var(--surface-2)] text-[var(--text-1)]">
          {o.label}
        </option>
      ))}
    </select>
  );
}

/* --- Combobox (buscador desplegable accesible) --- */

export function Combobox({
  options,
  value,
  onSelect,
  placeholder = "Buscar…",
  ariaLabel,
}: {
  options: Array<{ value: string; label: string; hint?: string }>;
  value?: string;
  onSelect: (value: string) => void;
  placeholder?: string;
  ariaLabel: string;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options.slice(0, 12);
    return options
      .filter((o) => o.label.toLowerCase().includes(q) || o.hint?.toLowerCase().includes(q))
      .slice(0, 12);
  }, [options, query]);

  const currentLabel = options.find((o) => o.value === value)?.label ?? "";

  return (
    <div className="relative">
      <div className="relative flex items-center">
        <Search size={14} strokeWidth={1.5} className="pointer-events-none absolute left-2.5 text-[var(--text-3)]" />
        <input
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-controls="combobox-list"
          aria-label={ariaLabel}
          value={open ? query : currentLabel}
          placeholder={placeholder}
          onFocus={() => {
            setQuery("");
            setOpen(true);
          }}
          onBlur={() => window.setTimeout(() => setOpen(false), 160)}
          onChange={(e) => setQuery(e.target.value)}
          className="h-8 w-full rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] pl-8 pr-2.5 text-[13px] text-[var(--text-1)] placeholder:text-[var(--text-3)]"
        />
      </div>
      {open && (
        <ul
          id="combobox-list"
          role="listbox"
          className="absolute z-40 mt-1 max-h-56 w-full overflow-y-auto rounded-[var(--radius-control)] border border-[var(--border-strong)] bg-[var(--surface-3)] p-1 shadow-[var(--shadow-float)]"
        >
          {filtered.length === 0 ? (
            <li className="px-2.5 py-2 text-[12px] text-[var(--text-3)]">Sin coincidencias</li>
          ) : (
            filtered.map((opt) => (
              <li key={opt.value} role="option" aria-selected={opt.value === value}>
                <button
                  type="button"
                  onMouseDown={(e) => {
                    e.preventDefault();
                    onSelect(opt.value);
                    setOpen(false);
                  }}
                  className={`flex w-full items-center justify-between rounded px-2.5 py-1.5 text-left text-[13px] cursor-pointer ${
                    opt.value === value
                      ? "bg-[var(--accent-muted)] text-[var(--accent)]"
                      : "text-[var(--text-1)] hover:bg-[var(--surface-2)]"
                  }`}
                >
                  <span className="truncate">{opt.label}</span>
                  {opt.hint && <span className="ml-2 text-[11px] text-[var(--text-3)]">{opt.hint}</span>}
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}

/* --- Tabs (Radix) --- */

export const Tabs = TabsPrimitive.Root;
export function TabsList({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <TabsPrimitive.List
      className={`inline-flex items-center gap-1 border-b border-[var(--border)] w-full ${className}`}
    >
      {children}
    </TabsPrimitive.List>
  );
}
export function TabsTrigger({
  value,
  children,
}: {
  value: string;
  children: ReactNode;
}) {
  return (
    <TabsPrimitive.Trigger
      value={value}
      className="px-3 py-2 text-[13px] font-medium text-[var(--text-2)] border-b-2 border-transparent data-[state=active]:border-[var(--accent)] data-[state=active]:text-[var(--text-1)] hover:text-[var(--text-1)] transition-colors cursor-pointer"
    >
      {children}
    </TabsPrimitive.Trigger>
  );
}
export const TabsContent = TabsPrimitive.Content;

/* --- Dialog (Radix) --- */

export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  maxWidth = "max-w-xl",
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  maxWidth?: string;
}) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-[2px]" />
        <DialogPrimitive.Content
          className={`fixed left-1/2 top-1/2 z-50 w-[92vw] ${maxWidth} max-h-[85vh] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-[var(--radius-panel)] border border-[var(--border-strong)] bg-[var(--surface-1)] p-5 shadow-[var(--shadow-float)]`}
        >
          <div className="flex items-start justify-between gap-4 pb-3 border-b border-[var(--border)]">
            <div>
              <DialogPrimitive.Title className="text-[16px] font-semibold text-[var(--text-1)]">
                {title}
              </DialogPrimitive.Title>
              {description && (
                <DialogPrimitive.Description className="mt-1 text-[13px] text-[var(--text-2)]">
                  {description}
                </DialogPrimitive.Description>
              )}
            </div>
            <DialogPrimitive.Close asChild>
              <button
                type="button"
                aria-label="Cerrar"
                className="rounded p-1 text-[var(--text-3)] hover:bg-[var(--surface-2)] hover:text-[var(--text-1)] cursor-pointer"
              >
                <X size={16} strokeWidth={1.5} />
              </button>
            </DialogPrimitive.Close>
          </div>
          <div className="mt-4">{children}</div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

/* --- ProgressBar (determinada e indeterminada) --- */

export function ProgressBar({
  value,
  label,
  indeterminate = false,
}: {
  value?: number; // 0..100
  label?: string;
  indeterminate?: boolean;
}) {
  const pct = Math.max(0, Math.min(100, value ?? 0));
  return (
    <div className="w-full space-y-1">
      {label && (
        <div className="flex items-center justify-between text-[12px] text-[var(--text-2)]">
          <span>{label}</span>
          {!indeterminate && <span className="font-mono-tabular">{Math.round(pct)} %</span>}
        </div>
      )}
      <div
        role="progressbar"
        aria-label={label ?? "Progreso"}
        aria-valuenow={indeterminate ? undefined : Math.round(pct)}
        aria-valuemin={0}
        aria-valuemax={100}
        className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--surface-3)]"
      >
        <div
          className={`h-full rounded-full bg-[var(--accent)] transition-transform duration-[var(--dur-base)] origin-left ${
            indeterminate ? "w-1/3 animate-pulse" : "w-full"
          }`}
          style={indeterminate ? undefined : { transform: `scaleX(${pct / 100})` }}
        />
      </div>
    </div>
  );
}

/* --- Skeleton, EmptyState, ErrorState --- */

export function Skeleton({ className = "h-5 w-full" }: { className?: string }) {
  return <div aria-hidden="true" className={`rounded bg-[var(--surface-3)] animate-pulse ${className}`} />;
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-[var(--radius-panel)] border border-dashed border-[var(--border-strong)] bg-[var(--surface-1)] p-6 text-center">
      <Inbox size={24} strokeWidth={1.5} className="text-[var(--text-3)] mb-2" />
      <p className="text-[14px] font-medium text-[var(--text-1)]">{title}</p>
      {description && <p className="mt-1 max-w-md text-[13px] text-[var(--text-2)]">{description}</p>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export function ErrorState({
  title = "No se pudo cargar esta información",
  message,
  code,
  onRetry,
}: {
  title?: string;
  message: string;
  code?: string;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="rounded-[var(--radius-panel)] border border-[var(--danger)]/40 bg-[var(--surface-1)] p-4"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle size={18} strokeWidth={1.5} className="mt-0.5 shrink-0 text-[var(--danger)]" />
        <div className="min-w-0 flex-1">
          <p className="text-[14px] font-semibold text-[var(--text-1)]">{title}</p>
          <p className="mt-1 text-[13px] text-[var(--text-2)]">{message}</p>
          {code && (
            <p className="mt-1 text-[12px] font-mono-tabular text-[var(--text-3)]">
              Código: {code}
            </p>
          )}
          {onRetry && (
            <div className="mt-3">
              <Button variant="secondary" size="sm" leftIcon={<RefreshCw size={13} />} onClick={onRetry}>
                Reintentar
              </Button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/* --- Toast viewport + aria-live --- */

export function ToastViewport() {
  const toasts = useMapStore((s) => s.toasts);
  const dismiss = useMapStore((s) => s.dismissToast);
  const live = useMapStore((s) => s.liveAnnouncement);

  const toneBorder = {
    info: "border-[var(--info)]/50",
    success: "border-[var(--success)]/60",
    warning: "border-[var(--warning)]/60",
    danger: "border-[var(--danger)]/60",
  };

  return (
    <>
      <div aria-live="polite" aria-atomic="true" className="sr-only">
        {live}
      </div>
      <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className={`pointer-events-auto flex items-start justify-between gap-3 rounded-[var(--radius-panel)] border bg-[var(--surface-2)] px-3.5 py-2.5 shadow-[var(--shadow-float)] ${toneBorder[t.tone ?? "info"]}`}
          >
            <div>
              <p className="text-[13px] font-medium text-[var(--text-1)]">{t.title}</p>
              {t.description && (
                <p className="mt-0.5 text-[12px] text-[var(--text-2)]">{t.description}</p>
              )}
            </div>
            <button
              type="button"
              aria-label="Cerrar notificación"
              onClick={() => dismiss(t.id)}
              className="text-[var(--text-3)] hover:text-[var(--text-1)] cursor-pointer"
            >
              <X size={14} />
            </button>
          </div>
        ))}
      </div>
    </>
  );
}
