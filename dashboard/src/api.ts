import type {
  AdminSession,
  ApiKeyCreated,
  ApiKeyInfo,
  BusinessInfo,
  IngestJobStatus,
  LeadItem,
  TenantAnalytics,
  TenantDetail,
  TenantSummary,
  WidgetConfig,
} from "./types";

const DEFAULT_API_URL =
  (import.meta.env?.VITE_API_URL as string | undefined) || "http://localhost:8000";

export function normalizeBackendUrl(rawUrl: string | undefined): string {
  const cleaned = (rawUrl || "").trim().replace(/\/+$/, "");
  return cleaned || DEFAULT_API_URL.replace(/\/+$/, "");
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(
  apiUrl: string,
  path: string,
  init: RequestInit = {},
  token?: string
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const resp = await fetch(`${normalizeBackendUrl(apiUrl)}${path}`, {
    ...init,
    headers,
  });

  if (resp.status === 204) {
    return undefined as T;
  }

  let data: Record<string, unknown> | null = null;
  try {
    data = (await resp.json()) as Record<string, unknown>;
  } catch {
    data = null;
  }

  if (!resp.ok) {
    const msg =
      (data && typeof data.message === "string" && data.message) ||
      (data && typeof data.detail === "string" && data.detail) ||
      `Request failed (${resp.status})`;
    throw new ApiError(msg, resp.status);
  }
  return data as T;
}

export async function loginAdmin(
  apiUrl: string,
  username: string,
  password: string
): Promise<AdminSession> {
  const cleanUrl = normalizeBackendUrl(apiUrl);
  const res = await requestJson<{
    access_token: string;
    username: string;
  }>(cleanUrl, "/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
  return {
    token: res.access_token,
    username: res.username,
    apiUrl: cleanUrl,
  };
}

export async function fetchAdminMe(
  apiUrl: string,
  token: string
): Promise<{ username: string; role: string }> {
  return requestJson(apiUrl, "/api/v1/auth/me", { method: "GET" }, token);
}

export async function listTenants(apiUrl: string, token: string): Promise<TenantSummary[]> {
  return requestJson(apiUrl, "/api/v1/admin/tenants", { method: "GET" }, token);
}

export async function createTenant(
  apiUrl: string,
  token: string,
  payload: {
    client_id: string;
    name?: string;
    allowed_domains?: string[];
  }
): Promise<TenantDetail> {
  return requestJson(
    apiUrl,
    "/api/v1/admin/tenants",
    { method: "POST", body: JSON.stringify(payload) },
    token
  );
}

export async function getTenantDetail(
  apiUrl: string,
  token: string,
  clientId: string
): Promise<TenantDetail> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}`,
    { method: "GET" },
    token
  );
}

export async function updateTenantSettings(
  apiUrl: string,
  token: string,
  clientId: string,
  payload: {
    name?: string;
    allowed_domains?: string[];
    widget_config?: WidgetConfig;
    business_info?: BusinessInfo;
    is_active?: boolean;
  }
): Promise<TenantDetail> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
    token
  );
}

export async function deleteTenantData(
  apiUrl: string,
  token: string,
  clientId: string
): Promise<{ documents_deleted: number; ingest_jobs_deleted: number }> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}/data`,
    { method: "DELETE" },
    token
  );
}

export async function triggerTenantIngest(
  apiUrl: string,
  token: string,
  clientId: string,
  payload: {
    url: string | string[];
    use_sitemap?: boolean;
    force_reindex?: boolean;
    resume?: boolean;
    max_urls?: number;
    include_paths?: string[];
    exclude_paths?: string[];
    render_js?: boolean;
  }
): Promise<{ job_id: string; status: string; message: string }> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}/ingest`,
    { method: "POST", body: JSON.stringify(payload) },
    token
  );
}

export async function listTenantIngestJobs(
  apiUrl: string,
  token: string,
  clientId: string
): Promise<IngestJobStatus[]> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}/ingest`,
    { method: "GET" },
    token
  );
}

export async function getTenantIngestJob(
  apiUrl: string,
  token: string,
  clientId: string,
  jobId: string
): Promise<IngestJobStatus> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}/ingest/${encodeURIComponent(jobId)}`,
    { method: "GET" },
    token
  );
}

export async function getTenantAnalytics(
  apiUrl: string,
  token: string,
  clientId: string
): Promise<TenantAnalytics> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}/analytics`,
    { method: "GET" },
    token
  );
}

export async function listTenantKeys(
  apiUrl: string,
  token: string,
  clientId: string
): Promise<ApiKeyInfo[]> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}/keys`,
    { method: "GET" },
    token
  );
}

export async function createTenantKey(
  apiUrl: string,
  token: string,
  clientId: string,
  name: string
): Promise<ApiKeyCreated> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}/keys`,
    { method: "POST", body: JSON.stringify({ name }) },
    token
  );
}

export async function revokeTenantKey(
  apiUrl: string,
  token: string,
  clientId: string,
  keyId: string
): Promise<void> {
  await requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}/keys/${encodeURIComponent(keyId)}`,
    { method: "DELETE" },
    token
  );
}

export async function listTenantLeads(
  apiUrl: string,
  token: string,
  clientId: string
): Promise<LeadItem[]> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}/leads`,
    { method: "GET" },
    token
  );
}

export async function updateLeadStatus(
  apiUrl: string,
  token: string,
  clientId: string,
  leadId: string,
  status: "new" | "contacted"
): Promise<LeadItem> {
  return requestJson(
    apiUrl,
    `/api/v1/admin/tenants/${encodeURIComponent(clientId)}/leads/${encodeURIComponent(leadId)}`,
    { method: "PATCH", body: JSON.stringify({ status }) },
    token
  );
}
