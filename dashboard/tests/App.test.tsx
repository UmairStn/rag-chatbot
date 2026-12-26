import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../src/App";
import indexCss from "../src/index.css?raw";

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const GRADIENT_PATTERN = /bg-gradient-|linear-gradient|radial-gradient|conic-gradient/i;

describe("RAG Admin Dashboard", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("logs in against a separate hosted backend URL and renders Overview analytics", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "https://api.example.com/api/v1/auth/login" && init?.method === "POST") {
        return jsonResponse({
          access_token: "jwt-token-123",
          token_type: "bearer",
          username: "admin",
          expires_in: 43200,
        });
      }
      if (url === "https://api.example.com/api/v1/auth/me") {
        return jsonResponse({ username: "admin", role: "admin" });
      }
      if (url === "https://api.example.com/api/v1/admin/tenants") {
        return jsonResponse([
          {
            id: "1",
            client_id: "shop_01",
            name: "Acme Shop",
            is_active: true,
            allowed_domains: ["https://acme.example.com"],
            document_count: 12,
            chunk_count: 84,
          },
        ]);
      }
      if (url === "https://api.example.com/api/v1/admin/tenants/shop_01/analytics") {
        return jsonResponse({
          client_id: "shop_01",
          total_documents: 12,
          total_chunks: 84,
          total_products: 9,
          total_sessions: 4,
          total_messages: 18,
          thumbs_up: 5,
          thumbs_down: 1,
          total_leads: 2,
          unanswered_questions: [
            {
              id: "msg-9",
              question: "Do you ship to Mars?",
              answer: "I don't have information about that right now.",
              feedback_score: -1,
              created_at: "2026-12-26T00:00:00Z",
            },
          ],
        });
      }
      return jsonResponse({ detail: `Unhandled mock: ${url}` }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<App />);
    expect(container.innerHTML).not.toMatch(GRADIENT_PATTERN);

    fireEvent.change(screen.getByLabelText(/Backend API URL/i), {
      target: { value: "https://api.example.com/" },
    });
    fireEvent.change(screen.getByLabelText(/Username/i), {
      target: { value: "admin" },
    });
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: "super-secret" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Sign In/i }));

    await waitFor(() => {
      expect(screen.getByText("Do you ship to Mars?")).toBeInTheDocument();
    });
    expect(screen.getByText("Downvoted")).toBeInTheDocument();
    expect(screen.getByText("84")).toBeInTheDocument();
  });

  it("supports creating a tenant, queueing ingestion, live widget preview, and updating lead status", async () => {
    localStorage.setItem(
      "rag_admin_session",
      JSON.stringify({
        token: "jwt-token-123",
        username: "admin",
        apiUrl: "https://api.hosted.test",
      })
    );

    const tenants = [
      {
        id: "1",
        client_id: "shop_01",
        name: "Acme Shop",
        is_active: true,
        allowed_domains: ["https://acme.example.com"],
        document_count: 10,
        chunk_count: 50,
      },
    ];
    let leadStatus: "new" | "contacted" = "new";

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";

      if (url === "https://api.hosted.test/api/v1/auth/me") {
        return jsonResponse({ username: "admin", role: "admin" });
      }
      if (url === "https://api.hosted.test/api/v1/admin/tenants" && method === "GET") {
        return jsonResponse(tenants);
      }
      if (url === "https://api.hosted.test/api/v1/admin/tenants" && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}")) as {
          client_id: string;
          name: string;
          allowed_domains: string[];
        };
        const created = {
          id: "2",
          client_id: body.client_id,
          name: body.name,
          allowed_domains: body.allowed_domains,
          widget_config: { title: `${body.name} Help`, primary_color: "#1e3a8a" },
          business_info: {},
          is_active: true,
        };
        tenants.push({
          ...created,
          document_count: 0,
          chunk_count: 0,
        });
        return jsonResponse(created, 201);
      }
      if (url.endsWith("/analytics")) {
        return jsonResponse({
          client_id: "shop_01",
          total_documents: 10,
          total_chunks: 50,
          total_products: 3,
          total_sessions: 2,
          total_messages: 6,
          thumbs_up: 2,
          thumbs_down: 0,
          total_leads: 1,
          unanswered_questions: [],
        });
      }
      if (url.endsWith("/ingest") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.endsWith("/ingest") && method === "POST") {
        return jsonResponse(
          { job_id: "job-abc-1234", status: "pending", message: "Queued" },
          202
        );
      }
      if (url.endsWith("/ingest/job-abc-1234")) {
        return jsonResponse({
          job_id: "job-abc-1234",
          client_id: "shop_02",
          status: "running",
          total_urls: 20,
          pages_scraped: 10,
          pages_skipped: 0,
          chunks_indexed: 45,
          progress_percent: 50,
          created_at: "2026-12-26T00:00:00Z",
        });
      }
      if (url.endsWith("/keys") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.includes("/admin/tenants/shop_02") && method === "GET" && !url.includes("/leads")) {
        return jsonResponse({
          id: "2",
          client_id: "shop_02",
          name: "Beta Store",
          allowed_domains: ["https://beta.example.com"],
          widget_config: {
            title: "Beta Help",
            greeting: "Welcome to Beta!",
            primary_color: "#1e3a8a",
            placeholder: "Ask anything...",
          },
          business_info: {},
          is_active: true,
        });
      }
      if (url.endsWith("/leads") && method === "GET") {
        return jsonResponse([
          {
            id: "lead-1",
            name: "Alice Buyer",
            email: "alice@example.com",
            phone: "555-0100",
            inquiry: "Bulk pricing request",
            source_query: "Do you offer bulk discounts?",
            status: leadStatus,
            created_at: "2026-12-26T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/leads/lead-1") && method === "PATCH") {
        leadStatus = "contacted";
        return jsonResponse({
          id: "lead-1",
          name: "Alice Buyer",
          email: "alice@example.com",
          phone: "555-0100",
          inquiry: "Bulk pricing request",
          source_query: "Do you offer bulk discounts?",
          status: "contacted",
          created_at: "2026-12-26T00:00:00Z",
        });
      }
      return jsonResponse({ detail: `Unhandled mock: ${method} ${url}` }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<App />);

    await waitFor(() => {
      expect(screen.getByLabelText("Select tenant")).toHaveValue("shop_01");
    });
    expect(container.innerHTML).not.toMatch(GRADIENT_PATTERN);

    // Create a new tenant
    fireEvent.click(screen.getByRole("button", { name: /^New$/i }));
    fireEvent.change(screen.getByLabelText(/Client ID/i), { target: { value: "shop_02" } });
    fireEvent.change(screen.getByLabelText(/Business Name/i), { target: { value: "Beta Store" } });
    fireEvent.change(screen.getByLabelText(/Allowed Domains/i), {
      target: { value: "https://beta.example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Create$/i }));

    await waitFor(() => {
      expect(screen.getByLabelText("Select tenant")).toHaveValue("shop_02");
    });

    // Train & Ingest tab
    fireEvent.click(screen.getByRole("button", { name: /Train & Ingest/i }));
    fireEvent.change(screen.getByLabelText(/Website URL/i), {
      target: { value: "https://beta.example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Start Ingestion/i }));

    await waitFor(() => {
      expect(screen.getByTestId("active-ingest-progress")).toHaveTextContent("50%");
    });
    expect(container.innerHTML).not.toMatch(GRADIENT_PATTERN);

    // Widget & Domains tab
    fireEvent.click(screen.getByRole("button", { name: /Widget & Domains/i }));
    await waitFor(() => {
      expect(screen.getByTestId("widget-preview")).toHaveTextContent("Beta Help");
    });
    fireEvent.change(screen.getByLabelText(/Widget Title/i), {
      target: { value: "Beta Support Live" },
    });
    expect(screen.getByTestId("widget-preview")).toHaveTextContent("Beta Support Live");
    expect(screen.getByTestId("embed-snippet")).toHaveTextContent(
      'data-api-url="https://api.hosted.test"'
    );
    expect(screen.getByTestId("embed-snippet")).toHaveTextContent('data-client-id="shop_02"');
    expect(screen.getByTestId("embed-snippet")).toHaveTextContent('data-primary-color="#1e3a8a"');

    // Preset color updates generated script snippet and toggle can omit it
    fireEvent.click(screen.getByRole("button", { name: /^Black$/i }));
    expect(screen.getByTestId("embed-snippet")).toHaveTextContent('data-primary-color="#09090b"');
    fireEvent.click(screen.getByRole("checkbox", { name: /Include data-primary-color/i }));
    expect(screen.getByTestId("embed-snippet")).not.toHaveTextContent("data-primary-color");
    expect(container.innerHTML).not.toMatch(GRADIENT_PATTERN);

    // Leads tab
    fireEvent.click(screen.getByRole("button", { name: /Leads/i }));
    await waitFor(() => {
      expect(screen.getByText("Alice Buyer")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /Mark Contacted/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Reopen/i })).toBeInTheDocument();
    });
    expect(container.innerHTML).not.toMatch(GRADIENT_PATTERN);
  });

  it("uses solid colors only with zero CSS gradients in index.css", () => {
    expect(indexCss).not.toMatch(GRADIENT_PATTERN);
  });
});
