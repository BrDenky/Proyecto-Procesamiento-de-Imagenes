/** Tokens y utilidades de animación (sección 11). */

import { useEffect, useState } from "react";

export const MOTION_DURATIONS = {
  instant: 0.1,
  fast: 0.16,
  base: 0.24,
  slow: 0.42,
  cameraMs: 1100,
  introCameraMs: 1600,
} as const;

export const EASE_ENTER: [number, number, number, number] = [0.2, 0, 0, 1];
export const EASE_EXIT: [number, number, number, number] = [0.4, 0, 1, 1];

export const PANEL_SPRING = {
  type: "spring" as const,
  stiffness: 380,
  damping: 36,
};

export function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState<boolean>(prefersReducedMotion);
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return reduced;
}
