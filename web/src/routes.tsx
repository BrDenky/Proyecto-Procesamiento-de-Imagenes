import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router";
import { Skeleton } from "@/components/ui";

const ExplorarPage = lazy(() =>
  import("@/features/explorar/ExplorarPage").then((m) => ({ default: m.ExplorarPage }))
);
const ValidarPage = lazy(() =>
  import("@/features/validar/ValidarPage").then((m) => ({ default: m.ValidarPage }))
);
const ResultadosPage = lazy(() =>
  import("@/features/resultados/ResultadosPage").then((m) => ({ default: m.ResultadosPage }))
);
const DatosPage = lazy(() =>
  import("@/features/datos/DatosPage").then((m) => ({ default: m.DatosPage }))
);
const DevComponentsPage = lazy(() =>
  import("@/features/shell/DevComponentsPage").then((m) => ({ default: m.DevComponentsPage }))
);

function RouteFallback() {
  return (
    <div className="p-6 max-w-5xl mx-auto space-y-4">
      <Skeleton className="h-8 w-56" />
      <Skeleton className="h-[420px] w-full" />
    </div>
  );
}

export function AppRoutes() {
  return (
    <Suspense fallback={<RouteFallback />}>
      <Routes>
        <Route path="/" element={<Navigate to="/explorar" replace />} />
        <Route path="/explorar" element={<ExplorarPage />} />
        <Route path="/validar" element={<ValidarPage />} />
        <Route path="/validar/:campana" element={<ValidarPage />} />
        <Route path="/resultados" element={<ResultadosPage />} />
        <Route path="/resultados/:seccion" element={<ResultadosPage />} />
        <Route path="/datos" element={<DatosPage />} />
        <Route path="/datos/:seccion" element={<DatosPage />} />
        {import.meta.env.DEV && <Route path="/dev/componentes" element={<DevComponentsPage />} />}
        <Route path="*" element={<Navigate to="/explorar" replace />} />
      </Routes>
    </Suspense>
  );
}
