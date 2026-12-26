export interface AdminSession {
  token: string;
  username: string;
  apiUrl: string;
}

export interface TenantSummary {
  id: string;
  client_id: string;
  name: string;
  is_active: boolean;
  allowed_domains: string[];
  document_count: number;
  chunk_count: number;
  created_at?: string | null;
}

export interface WidgetConfig {
  title?: string;
  greeting?: string;
  primary_color?: string;
  placeholder?: string;
}

export interface BusinessInfo {
  hours?: string;
  email?: string;
  phone?: string;
  address?: string;
  summary?: string;
}

export interface TenantDetail {
  id: string;
  client_id: string;
  name: string;
  allowed_domains: string[];
  widget_config: WidgetConfig;
  business_info: BusinessInfo;
  is_active: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface IngestJobStatus {
  job_id: string;
  client_id: string;
  status: string;
  total_urls: number;
  pages_scraped: number;
  pages_skipped: number;
  chunks_indexed: number;
  progress_percent: number;
  error_message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  created_at: string;
}

export interface UnansweredQuestion {
  id: string;
  question: string;
  answer: string;
  feedback_score?: number | null;
  created_at: string;
}

export interface TenantAnalytics {
  client_id: string;
  total_documents: number;
  total_chunks: number;
  total_products: number;
  total_sessions: number;
  total_messages: number;
  thumbs_up: number;
  thumbs_down: number;
  total_leads: number;
  unanswered_questions: UnansweredQuestion[];
}

export interface ApiKeyInfo {
  id: string;
  key_prefix: string;
  name: string;
  is_active: boolean;
  last_used_at?: string | null;
  created_at: string;
}

export interface ApiKeyCreated {
  id: string;
  client_id: string;
  name: string;
  key_prefix: string;
  api_key: string;
  created_at: string;
}

export interface LeadItem {
  id: string;
  session_id?: string | null;
  name: string;
  email: string;
  phone: string;
  inquiry: string;
  source_query: string;
  status: "new" | "contacted";
  created_at: string;
}
