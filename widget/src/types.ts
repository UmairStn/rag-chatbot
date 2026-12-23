export type WidgetPosition = "bottom-right" | "bottom-left";

export interface WidgetUserConfig {
  apiUrl?: string;
  clientId?: string;
  title?: string;
  greeting?: string;
  primaryColor?: string;
  placeholder?: string;
  stream?: boolean;
  position?: WidgetPosition;
}

export interface ResolvedWidgetConfig {
  apiBase: string;
  publicApiBase: string;
  clientId: string;
  title: string;
  greeting: string;
  primaryColor: string;
  placeholder: string;
  stream: boolean;
  position: WidgetPosition;
  overrides: Partial<Pick<WidgetUserConfig, "title" | "greeting" | "primaryColor" | "placeholder">>;
}

export interface PublicWidgetConfigResponse {
  client_id: string;
  title: string;
  greeting: string;
  primary_color: string;
  placeholder: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "bot";
  text: string;
  productLinks?: string[];
  isError?: boolean;
  retryQuery?: string;
}

export interface SseMetaPayload {
  session_id?: string;
  product_links?: string[];
}

export interface SseTokenPayload {
  text?: string;
}

export interface SseDonePayload {
  session_id?: string;
  answer?: string;
  product_links?: string[];
}

export interface SseErrorPayload {
  message?: string;
}

export interface WidgetHandle {
  open: () => void;
  close: () => void;
  toggle: () => void;
  clearSession: () => Promise<void>;
  destroy: () => void;
}
