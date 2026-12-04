/**
 * AI assistant chat API calls used by the always-mounted AI drawer (AiChatContext).
 * Also merged into `api` in `api/client.ts`, so `api.aiSendMessage()` etc. still work.
 */
import { API_BASE } from "@/api/apiBase";
import { ApiError, getTenantId, getToken, handleSessionExpiredUnauthorized, request } from "@/api/core";
import type { AiChatResponse, AiMessageResponse, AiSessionResponse } from "@/api/models";
import { parseFastApiErrorDetail } from "@/utils/fastApiDetail";

export type AiStreamHandlers = {
  onToken?: (text: string) => void;
  onMeta?: (data: Record<string, unknown>) => void;
  /** R1-4: a tool finished while the agent is still working (`tool_name` + short `summary`). */
  onToolProgress?: (toolName: string, summary: string) => void;
};

/** Exported for unit tests (P2-11 SSE client). */
export function parseSseBlocks(buffer: string): { events: { event: string; data: string }[]; rest: string } {
  const events: { event: string; data: string }[] = [];
  const parts = buffer.split("\n\n");
  const rest = parts.pop() ?? "";
  for (const block of parts) {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    }
    if (dataLines.length) events.push({ event, data: dataLines.join("\n") });
  }
  return { events, rest };
}

export const aiChatApi = {
  async aiListSessions(params?: { limit?: number; offset?: number }): Promise<AiSessionResponse[]> {
    const q = new URLSearchParams();
    if (params?.limit != null) q.set("limit", String(params.limit));
    if (params?.offset != null) q.set("offset", String(params.offset));
    const suffix = q.toString() ? `?${q.toString()}` : "";
    return request<AiSessionResponse[]>(`/api/v1/ai-tool/sessions${suffix}`);
  },
  async aiCreateSession(data?: { title?: string | null }): Promise<AiSessionResponse> {
    return request<AiSessionResponse>("/api/v1/ai-tool/sessions", {
      method: "POST",
      body: JSON.stringify({ title: data?.title ?? null }),
    });
  },
  async aiListMessages(sessionId: number): Promise<AiMessageResponse[]> {
    return request<AiMessageResponse[]>(`/api/v1/ai-tool/sessions/${sessionId}/messages`);
  },
  async aiSendMessage(
    sessionId: number,
    prompt: string,
    context?: { route?: string; record_type?: string; record_id?: number } | null,
  ): Promise<AiChatResponse> {
    return request<AiChatResponse>(`/api/v1/ai-tool/sessions/${sessionId}/messages`, {
      method: "POST",
      body: JSON.stringify(context ? { prompt, context } : { prompt }),
    });
  },
  /**
   * P2-11: fetch-based SSE (not EventSource) so Authorization / X-Tenant-Id headers work.
   * Resolves with the final AiChatResponse from the `done` event.
   */
  async aiSendMessageStream(
    sessionId: number,
    prompt: string,
    context?: { route?: string; record_type?: string; record_id?: number } | null,
    handlers?: AiStreamHandlers,
  ): Promise<AiChatResponse> {
    const tid = getTenantId();
    const token = getToken();
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      // Tells Nginx to skip gzip. Gzip holds the stream until it ends, so a failed
      // reply never reaches the screen.
      Accept: "text/event-stream",
    };
    if (tid) headers["X-Tenant-Id"] = String(tid);
    if (token) headers.Authorization = `Bearer ${token}`;
    const res = await fetch(`${API_BASE}/api/v1/ai-tool/sessions/${sessionId}/messages/stream`, {
      method: "POST",
      headers,
      body: JSON.stringify(context ? { prompt, context } : { prompt }),
    });
    if (!res.ok || !res.body) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      const parsed = parseFastApiErrorDetail((err as { detail?: unknown }).detail);
      if (res.status === 401) handleSessionExpiredUnauthorized(Boolean(token), parsed.code);
      throw new ApiError(parsed.message, res.status, res.headers.get("X-Request-Id"), parsed.code);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let donePayload: AiChatResponse | null = null;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parsed = parseSseBlocks(buffer);
      buffer = parsed.rest;
      for (const ev of parsed.events) {
        let data: Record<string, unknown> = {};
        try {
          data = JSON.parse(ev.data) as Record<string, unknown>;
        } catch {
          continue;
        }
        if (ev.event === "token" && typeof data.text === "string") handlers?.onToken?.(data.text);
        else if (ev.event === "meta") handlers?.onMeta?.(data);
        else if (ev.event === "tool_progress" && typeof data.tool_name === "string")
          handlers?.onToolProgress?.(data.tool_name, typeof data.summary === "string" ? data.summary : "");
        else if (ev.event === "error") {
          throw new ApiError(String(data.detail || "Stream failed"), Number(data.status_code) || 500);
        } else if (ev.event === "done") {
          donePayload = data as unknown as AiChatResponse;
        }
      }
    }
    if (!donePayload) throw new ApiError("Stream ended without a final answer", 502);
    return donePayload;
  },
  async aiApproveEscalation(
    sessionId: number,
    data: { message_id: number; tool_required: string; approved?: boolean },
  ): Promise<AiChatResponse> {
    return request<AiChatResponse>(`/api/v1/ai-tool/sessions/${sessionId}/approve-escalation`, {
      method: "POST",
      body: JSON.stringify({
        message_id: data.message_id,
        tool_required: data.tool_required,
        approved: data.approved ?? true,
      }),
    });
  },
};
