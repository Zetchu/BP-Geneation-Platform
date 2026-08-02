import { useMemo, useState, useEffect, useCallback } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useParams } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { CopilotKit } from '@copilotkit/react-core';
import { HttpAgent, type RunAgentInput, type BaseEvent } from '@ag-ui/client';
import type { Observable } from 'rxjs';
// CopilotKit styles are imported in main.tsx BEFORE index.css so our
// overrides (e.g. hiding the floating "Powered by CopilotKit" footer) win.

/**
 * HttpAgent subclass that implements connect() by delegating to run().
 * Prevents AGUIConnectNotImplementedError when CopilotKit calls connectAgent().
 */
class CopilotHttpAgent extends HttpAgent {
  protected connect(input: RunAgentInput): Observable<BaseEvent> {
    return this.run(input);
  }
}

import { WorkspacePage } from './pages/WorkspacePage';
import { InvestorWorkspacePage } from './pages/InvestorWorkspacePage';
import { InvestorBPViewPage } from './pages/InvestorBPViewPage';
import { LoginPage } from './pages/LoginPage';
import { SignupPage } from './pages/SignupPage';
import { AppRouter } from './pages/AppRouter';
import { EntrepreneurHomePage } from './pages/EntrepreneurHomePage';
import { EntrepreneurPublicProfilePage } from './pages/EntrepreneurPublicProfilePage';
import { InvestorStoragePage } from './pages/InvestorStoragePage';
import { LandingPage } from './pages/LandingPage';
import { ForEntrepreneursPage } from './pages/ForEntrepreneursPage';
import { ForInvestorsPage } from './pages/ForInvestorsPage';
import { AdminDashboardPage } from './pages/AdminDashboardPage';
import { NotFoundPage } from './pages/NotFoundPage';
import { ToastContainer } from './components/Toast';
import { ConfirmDialogHost } from './components/ConfirmDialog';
import { AuthProvider } from './contexts/AuthContext';
import { usePersonaAccent } from './hooks';
import { RouteGuard } from './components/RouteGuard';

const queryClient = new QueryClient();

// Default to relative path so the request goes through the Vite proxy.
// Works on localhost, benjbara.ddns.net, or any tunnel.
const BACKEND_URL = import.meta.env.VITE_API_URL || '';
const COPILOT_RUNTIME_URL = `${BACKEND_URL}/api/v1/copilot/runtime`;

/**
 * CopilotKit wrapper that includes entrepreneur context in headers.
 * Uses route params directly and listens for sessionStorage changes.
 */
function EntrepreneurCopilotKit({ children }: { children: React.ReactNode }) {
  // Get route params directly - this is the source of truth for IDs
  const { entrepreneurId, bpId } = useParams<{
    entrepreneurId: string;
    bpId?: string;
  }>();

  // Per-BP storage key — must match WorkspacePage's `convStorageKey`.
  // Reading the global `conversation_id` here used to leak the
  // previous BP's conversation_id into X-Conversation-Id headers
  // (so the backend would attribute new messages to the wrong BP's
  // thread). Scope by BP to break that leak.
  const convStorageKey = bpId ? `conversation_id:${bpId}` : null;

  const [conversationId, setConversationId] = useState<string | null>(
    convStorageKey ? sessionStorage.getItem(convStorageKey) : null,
  );

  // Re-read whenever the BP changes — the storage key changed.
  useEffect(() => {
    setConversationId(
      convStorageKey ? sessionStorage.getItem(convStorageKey) : null,
    );
  }, [convStorageKey]);

  // Listen for cross-window + same-window updates.
  useEffect(() => {
    const handleStorageChange = (e: StorageEvent) => {
      if (convStorageKey && e.key === convStorageKey) {
        setConversationId(e.newValue);
      }
    };
    const handleConversationChange = () => {
      setConversationId(
        convStorageKey ? sessionStorage.getItem(convStorageKey) : null,
      );
    };
    window.addEventListener('storage', handleStorageChange);
    window.addEventListener('conversationChanged', handleConversationChange);
    return () => {
      window.removeEventListener('storage', handleStorageChange);
      window.removeEventListener('conversationChanged', handleConversationChange);
    };
  }, [convStorageKey]);

  // Build headers from route params and conversation_id state
  const getHeaders = useCallback((): Record<string, string> => {
    const result: Record<string, string> = {};

    // Use route params as primary source - they're always current
    if (entrepreneurId) {
      result['X-Entrepreneur-Id'] = entrepreneurId;
      sessionStorage.setItem('entrepreneur_id', entrepreneurId);
    }

    if (bpId) {
      result['X-Business-Plan-Id'] = bpId;
      sessionStorage.setItem('business_plan_id', bpId);
    }

    // Use state-tracked conversation ID
    if (conversationId) {
      result['X-Conversation-Id'] = conversationId;
    }

    return result;
  }, [entrepreneurId, bpId, conversationId]);

  // Compute headers (will update when conversationId changes)
  const headers = getHeaders();

  // Create CopilotHttpAgent - recreate when headers change
  const devAgents = useMemo(() => ({
    default: new CopilotHttpAgent({
      agentId: 'default',
      url: COPILOT_RUNTIME_URL,
      headers,
    }),
  }), [JSON.stringify(headers)]);

  // Key for CopilotKit - only remount when entrepreneur or BP changes
  // Conversation changes are handled by CopilotChat's own key in WorkspacePage
  const copilotKey = `${entrepreneurId}-${bpId}`;

  return (
    <CopilotKit
      key={copilotKey}
      runtimeUrl={COPILOT_RUNTIME_URL}
      headers={headers}
      agent="default"
      showDevConsole={false}
      enableInspector={false}
      // @ts-expect-error - agents__unsafe_dev_only exists but types may be incomplete
      agents__unsafe_dev_only={devAgents}
    >
      {children}
    </CopilotKit>
  );
}

/**
 * CopilotKit wrapper for the investor persona.
 * Sends X-Actor-Type=investor + X-Investor-Id (and X-Business-Plan-Id when
 * the investor opens a specific BP). Routes the request to the investor
 * Deep Agent on the backend.
 */
function InvestorCopilotKit({ children }: { children: React.ReactNode }) {
  const { investorId, bpId } = useParams<{
    investorId: string;
    bpId?: string;
  }>();

  // Persona theming: investor surfaces render with the forest accent.
  // Every accent-* token resolves to forest green while this is mounted.
  // Shared with the chat-less investor routes (storage, public profile),
  // which claim the same accent via the hook directly.
  usePersonaAccent('forest');

  const headers: Record<string, string> = {
    'X-Actor-Type': 'investor',
  };
  if (investorId) headers['X-Investor-Id'] = investorId;
  if (bpId) headers['X-Business-Plan-Id'] = bpId;

  const devAgents = useMemo(
    () => ({
      default: new CopilotHttpAgent({
        agentId: 'default',
        url: COPILOT_RUNTIME_URL,
        headers,
      }),
    }),
    [JSON.stringify(headers)],
  );

  const copilotKey = `investor-${investorId}-${bpId ?? 'home'}`;

  return (
    <CopilotKit
      key={copilotKey}
      runtimeUrl={COPILOT_RUNTIME_URL}
      headers={headers}
      agent="default"
      showDevConsole={false}
      enableInspector={false}
      // @ts-expect-error - agents__unsafe_dev_only exists but types may be incomplete
      agents__unsafe_dev_only={devAgents}
    >
      {children}
    </CopilotKit>
  );
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastContainer />
      <ConfirmDialogHost />
      <BrowserRouter>
        <AuthProvider>
          <Routes>
            {/* Auth pages */}
            <Route path="/login" element={<LoginPage />} />
            <Route path="/signup" element={<SignupPage />} />

            {/* Public marketing surface */}
            <Route path="/" element={<LandingPage />} />
            <Route path="/for-entrepreneurs" element={<ForEntrepreneursPage />} />
            <Route path="/for-investors" element={<ForInvestorsPage />} />

            {/* Post-login dispatcher — routes by role */}
            <Route path="/app" element={<AppRouter />} />

            {/* Entrepreneur post-login home (Phase 4) */}
            <Route
              path="/app/entrepreneur"
              element={
                <RouteGuard requireRole={['entrepreneur', 'admin']}>
                  <EntrepreneurHomePage />
                </RouteGuard>
              }
            />

            {/* Public-to-investor entrepreneur profile (Phase 5) */}
            <Route
              path="/entrepreneurs/:entrepreneurId"
              element={
                <RouteGuard requireRole={['investor', 'admin']}>
                  <EntrepreneurPublicProfilePage />
                </RouteGuard>
              }
            />

            {/* Admin dashboard (Phase 8) */}
            <Route
              path="/admin"
              element={
                <RouteGuard requireRole="admin">
                  <AdminDashboardPage />
                </RouteGuard>
              }
            />

            {/* Entrepreneur workspace — auth-gated, role-restricted */}
            <Route
              path="/workspace/:entrepreneurId"
              element={
                <RouteGuard requireRole={['entrepreneur', 'admin']}>
                  <EntrepreneurCopilotKit>
                    <WorkspacePage />
                  </EntrepreneurCopilotKit>
                </RouteGuard>
              }
            />
            <Route
              path="/workspace/:entrepreneurId/:bpId"
              element={
                <RouteGuard requireRole={['entrepreneur', 'admin']}>
                  <EntrepreneurCopilotKit>
                    <WorkspacePage />
                  </EntrepreneurCopilotKit>
                </RouteGuard>
              }
            />

            {/* Investor routes — auth-gated. /investor (no id) becomes a
                redirect to the role dispatcher. */}
            <Route path="/investor" element={<Navigate to="/app" replace />} />
            <Route
              path="/investor/:investorId"
              element={
                <RouteGuard requireRole={['investor', 'admin']}>
                  <InvestorCopilotKit>
                    <InvestorWorkspacePage />
                  </InvestorCopilotKit>
                </RouteGuard>
              }
            />
            <Route
              path="/investor/:investorId/bp/:bpId"
              element={
                <RouteGuard requireRole={['investor', 'admin']}>
                  <InvestorCopilotKit>
                    <InvestorBPViewPage />
                  </InvestorCopilotKit>
                </RouteGuard>
              }
            />

            {/* Investor storage (Phase 3 — agentic enhancements) */}
            <Route
              path="/investor/:investorId/storage"
              element={
                <RouteGuard requireRole={['investor', 'admin']}>
                  <InvestorStoragePage />
                </RouteGuard>
              }
            />

            {/* Catch-all — explicit 404 instead of silent redirect to home.
                The previous redirect made misclicked / stale links feel like
                "the app forgot you". NotFoundPage shows the failed URL and
                a role-aware primary CTA. */}
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}

export default App;
