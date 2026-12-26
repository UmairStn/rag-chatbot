import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  BarChart3,
  Bot,
  Globe,
  LogOut,
  Palette,
  Plus,
  Users,
} from "lucide-react";
import { createTenant, fetchAdminMe, listTenants, normalizeBackendUrl } from "./api";
import { IngestionTab } from "./components/IngestionTab";
import { LeadsTab } from "./components/LeadsTab";
import { LoginView } from "./components/LoginView";
import { OverviewTab } from "./components/OverviewTab";
import { WidgetStudioTab } from "./components/WidgetStudioTab";
import type { AdminSession, TenantSummary } from "./types";

const SESSION_KEY = "rag_admin_session";

function readStoredSession(): AdminSession | null {
  try {
    const raw = localStorage.getItem(SESSION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as AdminSession;
    return parsed?.token ? parsed : null;
  } catch {
    return null;
  }
}

type ActiveTab = "overview" | "ingest" | "widget" | "leads";

export function App() {
  const defaultApiUrl = normalizeBackendUrl(undefined);
  const [session, setSession] = useState<AdminSession | null>(() => readStoredSession());
  const [tenants, setTenants] = useState<TenantSummary[]>([]);
  const [selectedClientId, setSelectedClientId] = useState<string>("");
  const [activeTab, setActiveTab] = useState<ActiveTab>("overview");
  const [showCreateModal, setShowCreateModal] = useState(false);

  const [newClientId, setNewClientId] = useState("");
  const [newName, setNewName] = useState("");
  const [newDomains, setNewDomains] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);

  const handleLogout = useCallback(() => {
    localStorage.removeItem(SESSION_KEY);
    setSession(null);
    setTenants([]);
    setSelectedClientId("");
  }, []);

  const refreshTenants = useCallback(
    async (activeSession: AdminSession) => {
      try {
        await fetchAdminMe(activeSession.apiUrl, activeSession.token);
        const list = await listTenants(activeSession.apiUrl, activeSession.token);
        setTenants(list);
        setSelectedClientId((prev) => {
          if (prev && list.some((t) => t.client_id === prev)) return prev;
          return list[0]?.client_id || "";
        });
      } catch (err: unknown) {
        if ((err as { status?: number })?.status === 401) {
          handleLogout();
        }
      }
    },
    [handleLogout]
  );

  useEffect(() => {
    if (session) {
      void refreshTenants(session);
    }
  }, [session, refreshTenants]);

  function handleLoginSuccess(next: AdminSession) {
    localStorage.setItem(SESSION_KEY, JSON.stringify(next));
    setSession(next);
  }

  async function handleCreateTenant(e: FormEvent) {
    e.preventDefault();
    if (!session) return;
    setCreateError(null);
    try {
      const domains = newDomains
        .split(/\r?\n|,/)
        .map((d) => d.trim())
        .filter(Boolean);
      const created = await createTenant(session.apiUrl, session.token, {
        client_id: newClientId.trim(),
        name: newName.trim() || newClientId.trim(),
        allowed_domains: domains,
      });
      setShowCreateModal(false);
      setNewClientId("");
      setNewName("");
      setNewDomains("");
      await refreshTenants(session);
      setSelectedClientId(created.client_id);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed to create tenant.");
    }
  }

  if (!session) {
    return <LoginView defaultApiUrl={defaultApiUrl} onSuccess={handleLoginSuccess} />;
  }

  const navItems: { id: ActiveTab; label: string; icon: typeof BarChart3 }[] = [
    { id: "overview", label: "Overview", icon: BarChart3 },
    { id: "ingest", label: "Train & Ingest", icon: Globe },
    { id: "widget", label: "Widget & Domains", icon: Palette },
    { id: "leads", label: "Leads", icon: Users },
  ];

  return (
    <div className="min-h-screen flex flex-col md:flex-row bg-slate-50">
      <aside className="w-full md:w-64 bg-zinc-950 text-white flex flex-col shrink-0">
        <div className="p-5 border-b border-zinc-800 flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-blue-900 flex items-center justify-center">
            <Bot className="w-4 h-4 text-white" />
          </div>
          <div className="min-w-0">
            <div className="text-sm font-semibold truncate">RAG Admin</div>
            <div className="text-[11px] text-slate-400 truncate">{session.apiUrl}</div>
          </div>
        </div>

        <div className="p-4 border-b border-zinc-800 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Client Tenant
            </span>
            <button
              type="button"
              onClick={() => setShowCreateModal(true)}
              className="inline-flex items-center gap-1 text-xs text-blue-300 hover:text-white cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              New
            </button>
          </div>
          <select
            aria-label="Select tenant"
            value={selectedClientId}
            onChange={(e) => setSelectedClientId(e.target.value)}
            className="w-full px-2.5 py-2 text-xs rounded-lg bg-zinc-900 border border-zinc-700 text-white focus:outline-none focus:border-blue-500"
          >
            {tenants.length === 0 ? (
              <option value="">No tenants yet</option>
            ) : (
              tenants.map((t) => (
                <option key={t.client_id} value={t.client_id}>
                  {t.name} ({t.client_id})
                </option>
              ))
            )}
          </select>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveTab(item.id)}
                className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium transition-colors cursor-pointer ${
                  active
                    ? "bg-blue-900 text-white"
                    : "text-slate-300 hover:bg-zinc-900 hover:text-white"
                }`}
              >
                <Icon className="w-4 h-4" />
                {item.label}
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-zinc-800 flex items-center justify-between text-xs text-slate-400">
          <span>Signed in: {session.username}</span>
          <button
            type="button"
            onClick={handleLogout}
            className="inline-flex items-center gap-1 text-slate-300 hover:text-white cursor-pointer"
          >
            <LogOut className="w-3.5 h-3.5" />
            Exit
          </button>
        </div>
      </aside>

      <main className="flex-1 p-6 md:p-8 max-w-6xl w-full mx-auto">
        {!selectedClientId ? (
          <div className="bg-white border border-slate-200 rounded-xl p-10 text-center space-y-4">
            <h2 className="text-lg font-semibold text-zinc-950">No Client Tenants Configured</h2>
            <p className="text-sm text-slate-600">
              Create your first client tenant to configure domains, crawl pages, and generate an embed snippet.
            </p>
            <button
              type="button"
              onClick={() => setShowCreateModal(true)}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-900 hover:bg-blue-800 text-white text-sm font-medium cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              Create First Tenant
            </button>
          </div>
        ) : (
          <div className="space-y-6">
            <div className="flex items-center justify-between">
              <h1 className="text-xl font-bold text-zinc-950">
                {tenants.find((t) => t.client_id === selectedClientId)?.name || selectedClientId}
                <span className="ml-2 text-xs font-mono font-normal text-slate-500">
                  ({selectedClientId})
                </span>
              </h1>
            </div>

            {activeTab === "overview" && (
              <OverviewTab
                session={session}
                clientId={selectedClientId}
                onUnauthorized={handleLogout}
              />
            )}
            {activeTab === "ingest" && (
              <IngestionTab
                session={session}
                clientId={selectedClientId}
                onUnauthorized={handleLogout}
              />
            )}
            {activeTab === "widget" && (
              <WidgetStudioTab
                session={session}
                clientId={selectedClientId}
                onUnauthorized={handleLogout}
              />
            )}
            {activeTab === "leads" && (
              <LeadsTab
                session={session}
                clientId={selectedClientId}
                onUnauthorized={handleLogout}
              />
            )}
          </div>
        )}
      </main>

      {showCreateModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center p-4 z-50">
          <div className="w-full max-w-md bg-white border border-slate-200 rounded-xl p-6 space-y-4">
            <h2 className="text-base font-semibold text-zinc-950">Create Client Tenant</h2>
            <form onSubmit={handleCreateTenant} className="space-y-3">
              <div>
                <label htmlFor="new-cid" className="block text-xs font-medium text-zinc-900 mb-1">
                  Client ID (slug)
                </label>
                <input
                  id="new-cid"
                  type="text"
                  required
                  value={newClientId}
                  onChange={(e) => setNewClientId(e.target.value)}
                  placeholder="shop_001"
                  className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg"
                />
              </div>
              <div>
                <label htmlFor="new-cname" className="block text-xs font-medium text-zinc-900 mb-1">
                  Business Name
                </label>
                <input
                  id="new-cname"
                  type="text"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="Acme Electronics"
                  className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg"
                />
              </div>
              <div>
                <label htmlFor="new-cdomains" className="block text-xs font-medium text-zinc-900 mb-1">
                  Allowed Domains
                </label>
                <input
                  id="new-cdomains"
                  type="text"
                  value={newDomains}
                  onChange={(e) => setNewDomains(e.target.value)}
                  placeholder="https://acme-shop.com"
                  className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg"
                />
              </div>

              {createError && <div className="text-xs text-red-700">{createError}</div>}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-medium text-zinc-800 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-1.5 rounded-lg bg-blue-900 hover:bg-blue-800 text-white text-xs font-medium cursor-pointer"
                >
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
