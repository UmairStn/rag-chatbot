import { useEffect, useState } from "react";
import { FileText, Layers, MessageSquare, Package, ThumbsDown, ThumbsUp, Users } from "lucide-react";
import { getTenantAnalytics } from "../api";
import type { AdminSession, TenantAnalytics } from "../types";

interface OverviewTabProps {
  session: AdminSession;
  clientId: string;
  onUnauthorized: () => void;
}

export function OverviewTab({ session, clientId, onUnauthorized }: OverviewTabProps) {
  const [analytics, setAnalytics] = useState<TenantAnalytics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    getTenantAnalytics(session.apiUrl, session.token, clientId)
      .then((res) => {
        if (active) setAnalytics(res);
      })
      .catch((err) => {
        if (!active) return;
        if (err?.status === 401) onUnauthorized();
        else setError(err instanceof Error ? err.message : "Failed to load analytics.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [session.apiUrl, session.token, clientId, onUnauthorized]);

  if (loading) {
    return <div className="text-sm text-slate-600 py-8">Loading tenant metrics...</div>;
  }

  if (error || !analytics) {
    return (
      <div className="bg-red-50 border border-red-200 text-red-700 rounded-xl p-4 text-sm">
        {error || "Unable to load analytics."}
      </div>
    );
  }

  const cards = [
    { label: "Documents", value: analytics.total_documents, icon: FileText },
    { label: "Chunks", value: analytics.total_chunks, icon: Layers },
    { label: "Products", value: analytics.total_products, icon: Package },
    { label: "Messages", value: analytics.total_messages, icon: MessageSquare },
    { label: "Captured Leads", value: analytics.total_leads, icon: Users },
  ];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        {cards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className="bg-white border border-slate-200 rounded-xl p-4 flex items-center justify-between"
            >
              <div>
                <div className="text-xs font-medium text-slate-500 uppercase tracking-wide">
                  {card.label}
                </div>
                <div className="text-2xl font-bold text-zinc-950 mt-1">{card.value}</div>
              </div>
              <div className="w-9 h-9 rounded-lg bg-slate-100 text-blue-900 flex items-center justify-center">
                <Icon className="w-4 h-4" />
              </div>
            </div>
          );
        })}
      </div>

      <div className="bg-white border border-slate-200 rounded-xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-sm font-semibold text-zinc-950">Visitor Feedback</h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Sessions: {analytics.total_sessions} across {analytics.total_messages} messages
          </p>
        </div>
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-100 text-zinc-950 text-sm font-medium">
            <ThumbsUp className="w-4 h-4 text-blue-900" />
            <span>{analytics.thumbs_up} Helpful</span>
          </div>
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-100 text-zinc-950 text-sm font-medium">
            <ThumbsDown className="w-4 h-4 text-zinc-700" />
            <span>{analytics.thumbs_down} Downvoted</span>
          </div>
        </div>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200">
          <h2 className="text-sm font-semibold text-zinc-950">
            Unanswered & Downvoted Questions
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Questions where the bot lacked information or received a thumbs-down rating
          </p>
        </div>
        {analytics.unanswered_questions.length === 0 ? (
          <div className="p-6 text-sm text-slate-500">
            No unanswered or downvoted questions recorded yet.
          </div>
        ) : (
          <div className="divide-y divide-slate-200">
            {analytics.unanswered_questions.map((item) => (
              <div key={item.id} className="p-4 space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-zinc-950">{item.question}</span>
                  {item.feedback_score === -1 && (
                    <span className="text-xs px-2 py-0.5 rounded bg-zinc-950 text-white">
                      Downvoted
                    </span>
                  )}
                </div>
                <p className="text-xs text-slate-600">{item.answer}</p>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
