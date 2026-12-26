import { useState, type FormEvent } from "react";
import { Lock, Server } from "lucide-react";
import { loginAdmin, normalizeBackendUrl } from "../api";
import type { AdminSession } from "../types";

interface LoginViewProps {
  defaultApiUrl: string;
  onSuccess: (session: AdminSession) => void;
}

export function LoginView({ defaultApiUrl, onSuccess }: LoginViewProps) {
  const [apiUrl, setApiUrl] = useState(defaultApiUrl);
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const session = await loginAdmin(normalizeBackendUrl(apiUrl), username, password);
      onSuccess(session);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <div className="w-full max-w-md bg-white border border-slate-200 rounded-xl p-8 shadow-sm">
        <div className="flex items-center gap-3 mb-6">
          <div className="w-10 h-10 rounded-lg bg-zinc-950 text-white flex items-center justify-center">
            <Lock className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold text-zinc-950">Admin Console</h1>
            <p className="text-xs text-slate-600">Owner-only multi-tenant RAG control panel</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label
              htmlFor="backend-url"
              className="block text-xs font-medium text-zinc-900 mb-1"
            >
              Backend API URL
            </label>
            <div className="relative">
              <Server className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
              <input
                id="backend-url"
                type="url"
                required
                value={apiUrl}
                onChange={(e) => setApiUrl(e.target.value)}
                placeholder="https://api.yourdomain.com"
                className="w-full pl-9 pr-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
              />
            </div>
          </div>

          <div>
            <label htmlFor="admin-user" className="block text-xs font-medium text-zinc-900 mb-1">
              Username
            </label>
            <input
              id="admin-user"
              type="text"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
            />
          </div>

          <div>
            <label htmlFor="admin-pass" className="block text-xs font-medium text-zinc-900 mb-1">
              Password
            </label>
            <input
              id="admin-pass"
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="ADMIN_PASSWORD or API_KEY"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
            />
          </div>

          {error && (
            <div
              role="alert"
              className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2"
            >
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full py-2.5 px-4 rounded-lg bg-blue-900 hover:bg-blue-800 disabled:opacity-60 text-white text-sm font-medium transition-colors cursor-pointer"
          >
            {loading ? "Signing in..." : "Sign In"}
          </button>
        </form>
      </div>
    </div>
  );
}
