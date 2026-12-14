/** Tema de Apache ECharts sincronizado con los tokens «Basalto» y «Caliza». */

import { prefersReducedMotion } from "./motion";

export interface ChartPalette {
  text1: string;
  text2: string;
  text3: string;
  border: string;
  surface2: string;
  accent: string;
  success: string;
  warning: string;
  danger: string;
}

export function getChartPalette(theme: "dark" | "light"): ChartPalette {
  if (theme === "light") {
    return {
      text1: "#18212A",
      text2: "#4A5866",
      text3: "#5C6874",
      border: "#D7DCD8",
      surface2: "#FFFFFF",
      accent: "#1F6FAE",
      success: "#25765A",
      warning: "#8A6100",
      danger: "#B8413A",
    };
  }
  return {
    text1: "#E7ECF0",
    text2: "#A3B0BC",
    text3: "#8694A2",
    border: "#2C3843",
    surface2: "#1C242C",
    accent: "#4C9BD6",
    success: "#3FA37F",
    warning: "#D9A33E",
    danger: "#D4574E",
  };
}

export function baseChartOptions(theme: "dark" | "light") {
  const p = getChartPalette(theme);
  const reduced = prefersReducedMotion();
  return {
    backgroundColor: "transparent",
    animation: !reduced,
    animationDuration: reduced ? 0 : 500,
    animationDurationUpdate: 0,
    textStyle: {
      fontFamily: "IBM Plex Sans, system-ui, sans-serif",
      color: p.text2,
      fontSize: 12,
    },
    tooltip: {
      backgroundColor: p.surface2,
      borderColor: p.border,
      borderWidth: 1,
      textStyle: {
        color: p.text1,
        fontFamily: "IBM Plex Sans, system-ui, sans-serif",
        fontSize: 12,
      },
    },
    grid: {
      left: 48,
      right: 16,
      top: 30,
      bottom: 36,
    },
  };
}
