import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";
import { Layout } from "@/components/Layout";
import { WorkspaceRoute } from "@/components/WorkspaceShell";
import { ApiError } from "@/lib/api";
import { RequireAuth } from "@/lib/auth";
import { AuditPage } from "@/pages/AuditPage";
import { CompliancePage } from "@/pages/CompliancePage";
import { DashboardPage } from "@/pages/DashboardPage";
import { DocumentsPage } from "@/pages/DocumentsPage";
import { ExceptionsPage } from "@/pages/ExceptionsPage";
import { ExposurePage } from "@/pages/ExposurePage";
import { ExtractedDataPage } from "@/pages/ExtractedDataPage";
import { IcNotesPage } from "@/pages/IcNotesPage";
import { IpoWorkingPage } from "@/pages/IpoWorkingPage";
import { LoginPage } from "@/pages/LoginPage";
import { OverviewPage } from "@/pages/OverviewPage";
import { PoliciesPage } from "@/pages/PoliciesPage";
import { TemplatesPage } from "@/pages/TemplatesPage";
import { UsersPage } from "@/pages/UsersPage";
import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
      refetchOnWindowFocus: false,
    },
  },
});

const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    element: (
      <RequireAuth>
        <Layout />
      </RequireAuth>
    ),
    children: [
      { path: "/", element: <DashboardPage /> },
      {
        path: "/ipo/:workspaceId",
        element: <WorkspaceRoute />,
        children: [
          { index: true, element: <OverviewPage /> },
          { path: "documents", element: <DocumentsPage /> },
          { path: "extracted", element: <ExtractedDataPage /> },
          { path: "working", element: <IpoWorkingPage /> },
          { path: "compliance", element: <CompliancePage /> },
          { path: "ic-notes", element: <IcNotesPage /> },
          { path: "exceptions", element: <ExceptionsPage /> },
          { path: "audit", element: <AuditPage /> },
        ],
      },
      { path: "/config/policies", element: <PoliciesPage /> },
      { path: "/config/exposure", element: <ExposurePage /> },
      { path: "/config/templates", element: <TemplatesPage /> },
      { path: "/config/users", element: <UsersPage /> },
    ],
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
