import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { aiChatApi } from "@/api/aiChat";
import type { AiMessageResponse, AiToolInvocationResult } from "@/api/client";
import { useAuth } from "@/context/AuthContext";
import i18n from "@/i18n";
import { agentToolLabel } from "@/pages/app/ai/utils/agentToolLabels";
import type { ScreenContext } from "@/lib/screenContext";

const LAST_SESSION_KEY = "p7_ai_last_session_id";

interface AiChatContextValue {
  activeSessionId: number | null;
  messages: AiMessageResponse[];
  loadingMessages: boolean;
  sending: boolean;
  approvingEscalationId: number | null;
  error: string;
  lastToolResults: AiToolInvocationResult[];
  widgetOpen: boolean;
  loadingBootstrap: boolean;
  setError: (value: string) => void;
  setActiveSessionId: (sessionId: number | null) => void;
  ensureSession: () => Promise<number | null>;
  createSession: () => Promise<number | null>;
  loadMessages: (sessionId?: number | null) => Promise<void>;
  sendMessage: (prompt: string, sessionId?: number | null, context?: ScreenContext | null) => Promise<boolean>;
  /** Open the drawer and ask about a specific record (list chip / Ctrl+K Ask). */
  askAboutRecord: (prompt: string, context: ScreenContext) => Promise<boolean>;
  approveEscalation: (messageId: number, toolRequired: string, sessionId?: number | null) => Promise<boolean>;
  cancelEscalation: (messageId: number) => void;
  setWidgetOpen: (open: boolean) => void;
  toggleWidget: () => void;
}

const AiChatContext = createContext<AiChatContextValue | null>(null);

function getSavedSessionId(): number | null {
  const raw = Number(localStorage.getItem(LAST_SESSION_KEY) || "0");
  return raw > 0 ? raw : null;
}

export function AiChatProvider({ children }: { children: React.ReactNode }) {
  const { me } = useAuth();
  const userId = me?.user_id ?? null;
  const [activeSessionId, setActiveSessionIdState] = useState<number | null>(null);
  const [messages, setMessages] = useState<AiMessageResponse[]>([]);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [sending, setSending] = useState(false);
  const [approvingEscalationId, setApprovingEscalationId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [lastToolResults, setLastToolResults] = useState<AiToolInvocationResult[]>([]);
  const [widgetOpen, setWidgetOpen] = useState(false);
  const [loadingBootstrap, setLoadingBootstrap] = useState(true);

  const setActiveSessionId = useCallback((sessionId: number | null) => {
    setActiveSessionIdState(sessionId);
    if (sessionId) {
      localStorage.setItem(LAST_SESSION_KEY, String(sessionId));
    } else {
      localStorage.removeItem(LAST_SESSION_KEY);
    }
  }, []);

  const pickOrCreateSession = useCallback(async (): Promise<number | null> => {
    setError("");
    try {
      const rows = await aiChatApi.aiListSessions({ limit: 50, offset: 0 });
      const saved = getSavedSessionId();
      const picked = saved && rows.some((x) => x.id === saved) ? saved : rows[0]?.id ?? null;
      if (picked) {
        setActiveSessionId(picked);
        return picked;
      }
      const created = await aiChatApi.aiCreateSession({ title: "New AI Session" });
      setActiveSessionId(created.id);
      return created.id;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to initialize AI session");
      return null;
    }
  }, [setActiveSessionId]);

  const ensureSession = useCallback(async (): Promise<number | null> => {
    if (activeSessionId) return activeSessionId;
    return pickOrCreateSession();
  }, [activeSessionId, pickOrCreateSession]);

  const createSession = useCallback(async (): Promise<number | null> => {
    setError("");
    try {
      const created = await aiChatApi.aiCreateSession({ title: "New AI Session" });
      setActiveSessionId(created.id);
      return created.id;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create AI session");
      return null;
    }
  }, [setActiveSessionId]);

  const loadMessages = useCallback(
    async (sessionId?: number | null) => {
      const sid = sessionId ?? activeSessionId;
      if (!sid) {
        setMessages([]);
        setLastToolResults([]);
        return;
      }
      setLoadingMessages(true);
      setError("");
      try {
        const rows = await aiChatApi.aiListMessages(sid);
        setMessages(rows);
        const lastAssistant = [...rows].reverse().find((x) => x.role === "assistant");
        const raw = (lastAssistant?.content_json || {}) as { tool_results?: AiToolInvocationResult[] };
        setLastToolResults(Array.isArray(raw.tool_results) ? raw.tool_results : []);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to load AI messages");
      } finally {
        setLoadingMessages(false);
      }
    },
    [activeSessionId]
  );

  // Load the chat only when the widget is first opened by a signed-in user (once per user),
  // so public pages and normal app navigation make no AI API calls.
  const bootstrappedUserIdRef = useRef<number | null>(null);
  useEffect(() => {
    if (!widgetOpen || userId === null || bootstrappedUserIdRef.current === userId) return;
    const switchedUser = bootstrappedUserIdRef.current !== null;
    bootstrappedUserIdRef.current = userId;
    if (switchedUser) {
      setMessages([]);
      setLastToolResults([]);
    }
    setLoadingBootstrap(true);
    void (async () => {
      const sid = await pickOrCreateSession();
      if (sid) await loadMessages(sid);
      setLoadingBootstrap(false);
    })();
  }, [widgetOpen, userId, pickOrCreateSession, loadMessages]);

  const sendMessage = useCallback(
    async (prompt: string, sessionId?: number | null, context?: ScreenContext | null) => {
      const sid = sessionId ?? activeSessionId ?? (await ensureSession());
      if (!sid) return false;
      if (sid !== activeSessionId) setActiveSessionId(sid);
      setSending(true);
      setError("");
      try {
        // P2-11: when ai_chat_streaming_v1 is on, stream live tokens (or finish-then-chunk).
        const streamOn = me?.feature_flags?.ai_chat_streaming_v1 === true;
        const tempUserId = -2;
        const tempAsstId = -1;
        if (streamOn) {
          setMessages((prev) => [
            ...prev,
            {
              id: tempUserId,
              session_id: sid,
              role: "user",
              content: prompt,
              content_json: null,
              created_at: new Date().toISOString(),
            },
            {
              id: tempAsstId,
              session_id: sid,
              role: "assistant",
              content: "",
              content_json: null,
              created_at: new Date().toISOString(),
            },
          ]);
        }
        const result = streamOn
          ? await aiChatApi.aiSendMessageStream(sid, prompt, context, {
              onToolProgress: (toolName) => {
                // R1-4: small status line until the first answer token arrives.
                const label = agentToolLabel(toolName);
                const progressText = i18n.t("aiChat.toolProgress", {
                  label,
                  defaultValue: `Checking ${label}…`,
                });
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === tempAsstId && (m.content_json as { tool_progress?: boolean } | null)?.tool_progress !== false
                      ? {
                          ...m,
                          content: progressText,
                          content_json: { tool_progress: true },
                        }
                      : m
                  )
                );
              },
              onToken: (text) => {
                setMessages((prev) =>
                  prev.map((m) => {
                    if (m.id !== tempAsstId) return m;
                    const showingProgress = (m.content_json as { tool_progress?: boolean } | null)?.tool_progress === true;
                    return showingProgress
                      ? { ...m, content: text, content_json: { tool_progress: false } }
                      : { ...m, content: (m.content || "") + text };
                  })
                );
              },
            })
          : await aiChatApi.aiSendMessage(sid, prompt, context);
        setMessages((prev) => {
          const cleaned = streamOn
            ? prev.filter((m) => m.id !== tempUserId && m.id !== tempAsstId)
            : prev;
          return [...cleaned, result.user_message, result.assistant_message];
        });
        setLastToolResults(result.tool_results || []);
        return true;
      } catch (e) {
        setMessages((prev) => prev.filter((m) => m.id !== -1 && m.id !== -2));
        // The server may already have saved this question's reply before the stream broke.
        try {
          const rows = await aiChatApi.aiListMessages(sid);
          const last = rows[rows.length - 1];
          const prev = rows[rows.length - 2];
          if (
            last?.role === "assistant" &&
            last.content.trim() &&
            prev?.role === "user" &&
            prev.content === prompt
          ) {
            setMessages(rows);
            const raw = (last.content_json || {}) as { tool_results?: AiToolInvocationResult[] };
            setLastToolResults(Array.isArray(raw.tool_results) ? raw.tool_results : []);
            setError("");
            return true;
          }
        } catch {
          // Keep the original send error below.
        }
        setError(e instanceof Error ? e.message : "Failed to send message");
        return false;
      } finally {
        setSending(false);
      }
    },
    [activeSessionId, ensureSession, setActiveSessionId, me?.feature_flags?.ai_chat_streaming_v1]
  );

  const approveEscalation = useCallback(
    async (messageId: number, toolRequired: string, sessionId?: number | null) => {
      const sid = sessionId ?? activeSessionId;
      if (!sid) return false;
      setApprovingEscalationId(messageId);
      setError("");
      try {
        const result = await aiChatApi.aiApproveEscalation(sid, {
          message_id: messageId,
          tool_required: toolRequired,
          approved: true,
        });
        setMessages((prev) => [...prev, result.assistant_message]);
        setLastToolResults(result.tool_results || []);
        return true;
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to approve escalation");
        return false;
      } finally {
        setApprovingEscalationId(null);
      }
    },
    [activeSessionId]
  );

  const cancelEscalation = useCallback((messageId: number) => {
    setMessages((prev) =>
      prev.map((msg) => {
        if (msg.id !== messageId) return msg;
        return {
          ...msg,
          content: "Escalation cancelled by user.",
          content_json: {
            ...(msg.content_json || {}),
            escalation_pending: false,
            escalation_cancelled: true,
          },
        };
      })
    );
  }, []);

  const toggleWidget = useCallback(() => setWidgetOpen((prev) => !prev), []);

  const askAboutRecord = useCallback(
    async (prompt: string, context: ScreenContext) => {
      setWidgetOpen(true);
      return sendMessage(prompt, null, context);
    },
    [sendMessage],
  );

  const value = useMemo<AiChatContextValue>(
    () => ({
      activeSessionId,
      messages,
      loadingMessages,
      sending,
      approvingEscalationId,
      error,
      lastToolResults,
      widgetOpen,
      loadingBootstrap,
      setError,
      setActiveSessionId,
      ensureSession,
      createSession,
      loadMessages,
      sendMessage,
      askAboutRecord,
      approveEscalation,
      cancelEscalation,
      setWidgetOpen,
      toggleWidget,
    }),
    [
      activeSessionId,
      messages,
      loadingMessages,
      sending,
      approvingEscalationId,
      error,
      lastToolResults,
      widgetOpen,
      loadingBootstrap,
      setActiveSessionId,
      ensureSession,
      createSession,
      loadMessages,
      sendMessage,
      askAboutRecord,
      approveEscalation,
      cancelEscalation,
      toggleWidget,
    ]
  );

  return <AiChatContext.Provider value={value}>{children}</AiChatContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAiChatContext() {
  const ctx = useContext(AiChatContext);
  if (!ctx) throw new Error("useAiChatContext must be used within AiChatProvider");
  return ctx;
}
