import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Play, RefreshCw, Trash2 } from "lucide-react";
import {
  deleteTenantData,
  getTenantIngestJob,
  listTenantIngestJobs,
  triggerTenantIngest,
} from "../api";
import type { AdminSession, IngestJobStatus } from "../types";

interface IngestionTabProps {
  session: AdminSession;
  clientId: string;
  onUnauthorized: () => void;
}

export function IngestionTab({ session, clientId, onUnauthorized }: IngestionTabProps) {
  const [urlInput, setUrlInput] = useState("");
  const [useSitemap, setUseSitemap] = useState(true);
  const [forceReindex, setForceReindex] = useState(false);
  const [resume, setResume] = useState(true);
  const [maxUrls, setMaxUrls] = useState(100);
  const [includePaths, setIncludePaths] = useState("");
  const [excludePaths, setExcludePaths] = useState("");

  const [jobs, setJobs] = useState<IngestJobStatus[]>([]);
  const [activeJob, setActiveJob] = useState<IngestJobStatus | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadJobs = useCallback(async () => {
    try {
      const list = await listTenantIngestJobs(session.apiUrl, session.token, clientId);
      setJobs(list);
      const running = list.find((j) => j.status === "pending" || j.status === "running");
      if (running) setActiveJob(running);
    } catch (err: unknown) {
      if ((err as { status?: number })?.status === 401) onUnauthorized();
    }
  }, [session.apiUrl, session.token, clientId, onUnauthorized]);

  useEffect(() => {
    setActiveJob(null);
    void loadJobs();
  }, [loadJobs]);

  useEffect(() => {
    if (!activeJob || (activeJob.status !== "pending" && activeJob.status !== "running")) {
      return;
    }
    const timer = window.setInterval(async () => {
      try {
        const latest = await getTenantIngestJob(
          session.apiUrl,
          session.token,
          clientId,
          activeJob.job_id
        );
        setActiveJob(latest);
        if (latest.status === "completed" || latest.status === "failed") {
          void loadJobs();
        }
      } catch {
        // ignore transient poll error
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [activeJob, session.apiUrl, session.token, clientId, loadJobs]);

  async function handleStartIngest(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    setSubmitting(true);
    try {
      const lines = urlInput
        .split(/\r?\n|,/)
        .map((s) => s.trim())
        .filter(Boolean);
      const urlPayload = lines.length <= 1 ? lines[0] || "" : lines;
      const inc = includePaths
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const exc = excludePaths
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);

      const res = await triggerTenantIngest(session.apiUrl, session.token, clientId, {
        url: urlPayload,
        use_sitemap: lines.length <= 1 ? useSitemap : false,
        force_reindex: forceReindex,
        resume,
        max_urls: maxUrls,
        include_paths: inc.length > 0 ? inc : undefined,
        exclude_paths: exc.length > 0 ? exc : undefined,
      });

      setMessage(res.message);
      const job = await getTenantIngestJob(session.apiUrl, session.token, clientId, res.job_id);
      setActiveJob(job);
      void loadJobs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start ingestion.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleWipeData() {
    if (!window.confirm(`Delete all indexed documents, chunks, and sessions for ${clientId}?`)) {
      return;
    }
    setError(null);
    setMessage(null);
    try {
      const res = await deleteTenantData(session.apiUrl, session.token, clientId);
      setMessage(`Deleted ${res.documents_deleted} document(s) and ${res.ingest_jobs_deleted} job(s).`);
      setActiveJob(null);
      void loadJobs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete tenant data.");
    }
  }

  return (
    <div className="space-y-6">
      <form
        onSubmit={handleStartIngest}
        className="bg-white border border-slate-200 rounded-xl p-6 space-y-4"
      >
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-zinc-950">Train Website Content</h2>
            <p className="text-xs text-slate-500">
              Runs in committed batches (resume supported if interrupted mid-crawl)
            </p>
          </div>
          <button
            type="button"
            onClick={handleWipeData}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-red-300 text-red-700 hover:bg-red-50 cursor-pointer"
          >
            <Trash2 className="w-3.5 h-3.5" />
            Wipe Tenant Data
          </button>
        </div>

        <div>
          <label htmlFor="ingest-url" className="block text-xs font-medium text-zinc-900 mb-1">
            Website URL (or comma/newline-separated URLs)
          </label>
          <textarea
            id="ingest-url"
            rows={2}
            required
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            placeholder="https://example-shop.com"
            className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
          />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label htmlFor="max-urls" className="block text-xs font-medium text-zinc-900 mb-1">
              Max URLs
            </label>
            <input
              id="max-urls"
              type="number"
              min={1}
              max={1000}
              value={maxUrls}
              onChange={(e) => setMaxUrls(Number(e.target.value) || 100)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
            />
          </div>
          <div>
            <label htmlFor="inc-paths" className="block text-xs font-medium text-zinc-900 mb-1">
              Include Paths (optional)
            </label>
            <input
              id="inc-paths"
              type="text"
              value={includePaths}
              onChange={(e) => setIncludePaths(e.target.value)}
              placeholder="/products/, /faq"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
            />
          </div>
          <div>
            <label htmlFor="exc-paths" className="block text-xs font-medium text-zinc-900 mb-1">
              Exclude Paths (optional)
            </label>
            <input
              id="exc-paths"
              type="text"
              value={excludePaths}
              onChange={(e) => setExcludePaths(e.target.value)}
              placeholder="/blog/, /tags/"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
            />
          </div>
        </div>

        <div className="flex flex-wrap gap-6 text-xs text-zinc-900">
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={useSitemap}
              onChange={(e) => setUseSitemap(e.target.checked)}
              className="accent-blue-900"
            />
            Use Sitemap (`sitemap.xml`)
          </label>
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={resume}
              onChange={(e) => setResume(e.target.checked)}
              className="accent-blue-900"
            />
            Resume (skip committed pages)
          </label>
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={forceReindex}
              onChange={(e) => setForceReindex(e.target.checked)}
              className="accent-blue-900"
            />
            Force Reindex
          </label>
        </div>

        {error && (
          <div className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
            {error}
          </div>
        )}
        {message && (
          <div className="text-xs text-blue-900 bg-slate-100 border border-slate-200 rounded-lg px-3 py-2">
            {message}
          </div>
        )}

        <button
          type="submit"
          disabled={submitting}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-900 hover:bg-blue-800 disabled:opacity-60 text-white text-sm font-medium cursor-pointer"
        >
          <Play className="w-4 h-4" />
          {submitting ? "Queueing..." : "Start Ingestion"}
        </button>
      </form>

      {activeJob && (
        <div
          data-testid="active-ingest-progress"
          className="bg-white border border-slate-200 rounded-xl p-5 space-y-3"
        >
          <div className="flex items-center justify-between text-sm">
            <span className="font-semibold text-zinc-950">
              Job {activeJob.job_id.slice(0, 8)} —{" "}
              <span className="uppercase text-blue-900">{activeJob.status}</span>
            </span>
            <span className="font-mono text-xs text-slate-600">
              {activeJob.progress_percent}% ({activeJob.pages_scraped} scraped,{" "}
              {activeJob.pages_skipped} skipped / {activeJob.total_urls} total ·{" "}
              {activeJob.chunks_indexed} chunks)
            </span>
          </div>
          <div className="w-full h-2.5 bg-slate-200 rounded-full overflow-hidden">
            <div
              className="h-full bg-blue-900 transition-all duration-300"
              style={{ width: `${Math.min(100, Math.max(0, activeJob.progress_percent))}%` }}
            />
          </div>
          {activeJob.error_message && (
            <div className="text-xs text-red-700">{activeJob.error_message}</div>
          )}
        </div>
      )}

      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-zinc-950">Ingestion Job History</h3>
          <button
            type="button"
            onClick={() => void loadJobs()}
            className="inline-flex items-center gap-1 text-xs text-blue-900 hover:underline cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
        {jobs.length === 0 ? (
          <div className="p-6 text-sm text-slate-500">No ingestion jobs yet for {clientId}.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                <tr>
                  <th className="py-2.5 px-4 font-medium">Status</th>
                  <th className="py-2.5 px-4 font-medium">Progress</th>
                  <th className="py-2.5 px-4 font-medium">Scraped / Skipped</th>
                  <th className="py-2.5 px-4 font-medium">Chunks</th>
                  <th className="py-2.5 px-4 font-medium">Created</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {jobs.map((job) => (
                  <tr key={job.job_id} className="hover:bg-slate-50">
                    <td className="py-2.5 px-4 font-semibold uppercase text-zinc-950">
                      {job.status}
                    </td>
                    <td className="py-2.5 px-4">{job.progress_percent}%</td>
                    <td className="py-2.5 px-4">
                      {job.pages_scraped} / {job.pages_skipped} (of {job.total_urls})
                    </td>
                    <td className="py-2.5 px-4">{job.chunks_indexed}</td>
                    <td className="py-2.5 px-4 text-slate-500">
                      {new Date(job.created_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
