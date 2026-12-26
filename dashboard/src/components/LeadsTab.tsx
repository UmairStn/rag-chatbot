import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Mail, Phone } from "lucide-react";
import { listTenantLeads, updateLeadStatus } from "../api";
import type { AdminSession, LeadItem } from "../types";

interface LeadsTabProps {
  session: AdminSession;
  clientId: string;
  onUnauthorized: () => void;
}

export function LeadsTab({ session, clientId, onUnauthorized }: LeadsTabProps) {
  const [leads, setLeads] = useState<LeadItem[]>([]);
  const [filter, setFilter] = useState<"all" | "new" | "contacted">("all");
  const [loading, setLoading] = useState(true);

  const loadLeads = useCallback(async () => {
    setLoading(true);
    try {
      const items = await listTenantLeads(session.apiUrl, session.token, clientId);
      setLeads(items);
    } catch (err: unknown) {
      if ((err as { status?: number })?.status === 401) onUnauthorized();
    } finally {
      setLoading(false);
    }
  }, [session.apiUrl, session.token, clientId, onUnauthorized]);

  useEffect(() => {
    void loadLeads();
  }, [loadLeads]);

  async function handleToggleStatus(lead: LeadItem) {
    const nextStatus = lead.status === "new" ? "contacted" : "new";
    const updated = await updateLeadStatus(
      session.apiUrl,
      session.token,
      clientId,
      lead.id,
      nextStatus
    );
    setLeads((prev) => prev.map((item) => (item.id === lead.id ? updated : item)));
  }

  const visible = leads.filter((l) => filter === "all" || l.status === filter);

  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
      <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-zinc-950">Captured Visitor Leads</h2>
          <p className="text-xs text-slate-500">
            Contacts captured by the agentic `capture_lead` tool
          </p>
        </div>
        <div className="flex items-center gap-1.5">
          {(["all", "new", "contacted"] as const).map((statusKey) => (
            <button
              key={statusKey}
              type="button"
              onClick={() => setFilter(statusKey)}
              className={`px-3 py-1 rounded-lg text-xs font-medium capitalize cursor-pointer ${
                filter === statusKey
                  ? "bg-blue-900 text-white"
                  : "bg-slate-100 text-zinc-800 hover:bg-slate-200"
              }`}
            >
              {statusKey}
            </button>
          ))}
        </div>
      </div>

      {loading ? (
        <div className="p-6 text-sm text-slate-500">Loading leads...</div>
      ) : visible.length === 0 ? (
        <div className="p-6 text-sm text-slate-500">No leads match this filter yet.</div>
      ) : (
        <div className="divide-y divide-slate-200">
          {visible.map((lead) => (
            <div
              key={lead.id}
              className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-zinc-950">
                    {lead.name || "Unnamed Visitor"}
                  </span>
                  <span
                    className={`text-xs px-2 py-0.5 rounded font-medium ${
                      lead.status === "contacted"
                        ? "bg-slate-200 text-slate-700"
                        : "bg-blue-900 text-white"
                    }`}
                  >
                    {lead.status}
                  </span>
                </div>
                <p className="text-xs text-zinc-800">{lead.inquiry}</p>
                <div className="flex flex-wrap items-center gap-4 text-xs text-slate-500">
                  {lead.email && (
                    <span className="inline-flex items-center gap-1">
                      <Mail className="w-3.5 h-3.5" />
                      {lead.email}
                    </span>
                  )}
                  {lead.phone && (
                    <span className="inline-flex items-center gap-1">
                      <Phone className="w-3.5 h-3.5" />
                      {lead.phone}
                    </span>
                  )}
                  <span>{new Date(lead.created_at).toLocaleString()}</span>
                </div>
              </div>

              <button
                type="button"
                onClick={() => void handleToggleStatus(lead)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 hover:border-blue-900 text-xs font-medium text-zinc-950 cursor-pointer self-start sm:self-center"
              >
                <CheckCircle2 className="w-3.5 h-3.5 text-blue-900" />
                {lead.status === "new" ? "Mark Contacted" : "Reopen"}
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
