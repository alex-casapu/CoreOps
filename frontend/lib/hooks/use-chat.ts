"use client";

/**
 * useChat — WebSocket hook for real-time conversation with streaming tokens.
 *
 * Lifecycle:
 *   1. On mount: fetch conversation history from REST API and pre-populate messages.
 *   2. After history loads (or fails): open WebSocket so new messages append in order.
 *
 * Protocol:
 *   send:    {type: "message", content: string}
 *   receive: {type: "token",            content: string}
 *          | {type: "message_complete", message_id: string, conversation_id: string}
 *          | {type: "connection_required", category: string, providers: string[]}
 *          | {type: "pending_action",  action_id: string, ...}
 *          | {type: "error",           detail: string}
 *
 * Auth: session token sent as Bearer header (REST) and WS query param.
 */

import {
  type Dispatch,
  type SetStateAction,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

const BACKEND_HTTP = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

export type PendingActionPreview = {
  action_id: string;
  action_type: string;
  payload: Record<string, unknown>;
  risk_level: string;
};

/** Emitted by the server while the agent is executing a tool call. */
export type AgentAction = {
  tool: string; // e.g. "python_exec", "email.read_inbox"
  status: "running" | "done" | "error";
  preview?: string; // short result summary (done only)
};

/** Emitted by the server when the agent generated a downloadable document. */
export type GeneratedDocument = {
  id: string;
  filename: string;
  mime_type: string;
  title: string;
};

/** Emitted by the server when a required connector is not yet configured. */
export type ConnectionRequired = {
  category: string; // "email" | "calendar" | "messaging" | "composio"
  providers: string[]; // ["gmail", "outlook", "imap"] or ["composio_github"] etc.
  toolkit?: string; // composio only — the toolkit slug (e.g. "github")
  redirect_url?: string; // composio only — pre-computed OAuth redirect URL
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  pending?: boolean; // optimistic user message before server acknowledges
  streaming?: boolean; // assistant message currently receiving tokens
  pending_action?: PendingActionPreview; // inline approval card
  connection_required?: ConnectionRequired; // inline "connect your account" card
  document?: GeneratedDocument; // inline generated-document card (preview/download)
  proactive?: boolean; // message pushed by the background agent (not a reply)
};

export type ConnectionStatus = "connecting" | "connected" | "disconnected" | "error";

/** One full LLM context snapshot, emitted by the backend when DEBUG_LLM_PROMPTS=true */
export type DebugFrame = {
  id: string; // client-generated, for React keys
  timestamp: string; // ISO
  intent: string | null;
  messages: Array<{ role: string; content: string }>;
  injected: {
    memory_context: string | null;
    tool_results: string | null;
    connection_required: Record<string, unknown> | null;
  };
  model_tier: string;
};

type UseChatOptions = {
  conversationId: string;
  sessionToken: string;
  initialMessages?: ChatMessage[];
};

type UseChatReturn = {
  messages: ChatMessage[];
  setMessages: Dispatch<SetStateAction<ChatMessage[]>>;
  status: ConnectionStatus;
  isStreaming: boolean;
  historyLoading: boolean;
  send: (content: string) => void;
  debugFrames: DebugFrame[];
  clearDebugFrames: () => void;
  agentActions: AgentAction[]; // live tool execution events
};

const BACKEND_WS =
  process.env.NEXT_PUBLIC_BACKEND_WS_URL ??
  (typeof window !== "undefined"
    ? window.location.origin.replace(/^http/, "ws").replace(":3000", ":8000")
    : "ws://localhost:8000");

const MAX_RECONNECT_DELAY_MS = 30_000;
const INITIAL_RECONNECT_DELAY_MS = 1_000;

/** Stable ID used for the in-flight streaming message until server confirms. */
const STREAMING_PLACEHOLDER_ID = "__streaming__";

export function useChat({
  conversationId,
  sessionToken,
  initialMessages = [],
}: UseChatOptions): UseChatReturn {
  const [messages, setMessages] = useState<ChatMessage[]>(initialMessages);
  const [status, setStatus] = useState<ConnectionStatus>("connecting");
  const [isStreaming, setIsStreaming] = useState(false);
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [debugFrames, setDebugFrames] = useState<DebugFrame[]>([]);
  const [agentActions, setAgentActions] = useState<AgentAction[]>([]);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectDelayRef = useRef(INITIAL_RECONNECT_DELAY_MS);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mountedRef = useRef(true);

  // Effect 1: fetch history first, then signal WS to connect
  useEffect(() => {
    mountedRef.current = true;
    setHistoryLoading(true);

    const url = `${BACKEND_HTTP}/api/conversations/${conversationId}/messages?limit=50`;
    fetch(url, {
      headers: { Authorization: `Bearer ${sessionToken}` },
    })
      .then((res) => {
        if (!res.ok) throw new Error(`History fetch failed: ${res.status}`);
        return res.json() as Promise<{ id: string; role: string; content: string }[]>;
      })
      .then((data) => {
        if (!mountedRef.current) return;
        const history: ChatMessage[] = data
          .filter((m) => m.role === "user" || m.role === "assistant")
          .map((m) => ({
            id: String(m.id),
            role: m.role as "user" | "assistant",
            content: m.content,
          }));
        setMessages(history);
      })
      .catch(() => {
        // History unavailable — start with empty messages; WS still connects
      })
      .finally(() => {
        if (!mountedRef.current) return;
        setHistoryLoading(false);
        setHistoryLoaded(true);
      });

    return () => {
      mountedRef.current = false;
    };
  }, [conversationId, sessionToken]);

  const connect = useCallback(() => {
    if (!mountedRef.current) return;
    if (!sessionToken) return; // wait for auth session to load

    const url = `${BACKEND_WS}/api/ws/chat/${conversationId}?token=${encodeURIComponent(sessionToken)}`;
    const ws = new WebSocket(url);
    wsRef.current = ws;
    setStatus("connecting");

    ws.onopen = () => {
      if (!mountedRef.current) return;
      setStatus("connected");
      reconnectDelayRef.current = INITIAL_RECONNECT_DELAY_MS;
    };

    ws.onmessage = (event: MessageEvent<string>) => {
      if (!mountedRef.current) return;
      try {
        const data = JSON.parse(event.data) as {
          type: string;
          content?: string;
          message_id?: string;
          conversation_id?: string;
          user_message_id?: string;
          detail?: string;
          // pending_action fields
          action_id?: string;
          action_type?: string;
          payload?: Record<string, unknown>;
          risk_level?: string;
          // connection_required fields
          category?: string;
          providers?: string[];
          toolkit?: string;
          redirect_url?: string;
          // document fields
          id?: string;
          filename?: string;
          mime_type?: string;
          title?: string;
          // agent_action fields
          tool?: string;
          status?: string;
          preview?: string;
          // debug_context fields
          intent?: string;
          messages?: Array<{ role: string; content: string }>;
          injected?: DebugFrame["injected"];
          model_tier?: string;
        };

        if (data.type === "agent_action" && data.tool) {
          // Agent is executing a tool — update live action list
          const action: AgentAction = {
            tool: data.tool as string,
            status: (data.status as AgentAction["status"]) ?? "running",
            preview: data.preview as string | undefined,
          };
          setAgentActions((prev) => {
            // Update existing entry for this tool or append new one
            const idx = prev.findLastIndex((a) => a.tool === action.tool && a.status === "running");
            if (idx >= 0 && action.status === "done") {
              return [...prev.slice(0, idx), action, ...prev.slice(idx + 1)];
            }
            return [...prev, action];
          });
        } else if (data.type === "token" && data.content !== undefined) {
          // First token — clear agent actions (agent finished thinking, now responding)
          setAgentActions([]);
          setIsStreaming(true);
          setMessages((prev) => {
            const lastMsg = prev[prev.length - 1];

            // If there's already a streaming placeholder, append to it
            if (lastMsg?.streaming && lastMsg.id === STREAMING_PLACEHOLDER_ID) {
              return [
                ...prev.slice(0, -1),
                { ...lastMsg, content: lastMsg.content + data.content },
              ];
            }

            // First token — insert the streaming placeholder
            return [
              ...prev,
              {
                id: STREAMING_PLACEHOLDER_ID,
                role: "assistant",
                content: data.content ?? "",
                streaming: true,
              },
            ];
          });
        } else if (data.type === "message_complete") {
          // Finalise the streaming message and clear pending flag from user messages
          setIsStreaming(false);
          setMessages((prev) =>
            prev.map((m) => {
              if (m.id === STREAMING_PLACEHOLDER_ID) {
                return { ...m, id: data.message_id ?? crypto.randomUUID(), streaming: false };
              }
              if (m.pending) {
                return { ...m, pending: false };
              }
              return m;
            }),
          );
        } else if (data.type === "pending_action" && data.action_id) {
          // Attach approval card to the last assistant message
          const preview: PendingActionPreview = {
            action_id: data.action_id,
            action_type: data.action_type ?? "",
            payload: data.payload ?? {},
            risk_level: data.risk_level ?? "write_external",
          };
          setMessages((prev) => {
            const lastAssistant = [...prev].reverse().find((m) => m.role === "assistant");
            if (!lastAssistant) return prev;
            return prev.map((m) =>
              m.id === lastAssistant.id ? { ...m, pending_action: preview } : m,
            );
          });
        } else if (data.type === "document" && data.id) {
          // Attach generated-document card to the last assistant message
          const doc: GeneratedDocument = {
            id: data.id,
            filename: data.filename ?? "documento",
            mime_type: data.mime_type ?? "application/octet-stream",
            title: data.title ?? data.filename ?? "Documento",
          };
          setMessages((prev) => {
            const lastAssistant = [...prev].reverse().find((m) => m.role === "assistant");
            if (!lastAssistant) return prev;
            return prev.map((m) => (m.id === lastAssistant.id ? { ...m, document: doc } : m));
          });
        } else if (data.type === "connection_required" && data.category) {
          // Attach inline "connect your account" card to the last assistant message
          const cr: ConnectionRequired = {
            category: data.category,
            providers: (data.providers as string[]) ?? [],
            toolkit: data.toolkit,
            redirect_url: data.redirect_url,
          };
          setMessages((prev) => {
            const lastAssistant = [...prev].reverse().find((m) => m.role === "assistant");
            if (!lastAssistant) return prev;
            return prev.map((m) =>
              m.id === lastAssistant.id ? { ...m, connection_required: cr } : m,
            );
          });
        } else if (data.type === "proactive_message" && data.content) {
          // Proactive message pushed by the background agent
          setMessages((prev) => [
            ...prev,
            {
              id: data.message_id ?? crypto.randomUUID(),
              role: "assistant" as const,
              content: data.content ?? "",
              proactive: true,
            },
          ]);
        } else if (data.type === "debug_context") {
          // Backend sent a full LLM context snapshot — store for debug panel
          const frame: DebugFrame = {
            id: crypto.randomUUID(),
            timestamp: new Date().toISOString(),
            intent: data.intent ?? null,
            messages: data.messages ?? [],
            injected: data.injected ?? {
              memory_context: null,
              tool_results: null,
              connection_required: null,
            },
            model_tier: data.model_tier ?? "economy",
          };
          setDebugFrames((prev) => [frame, ...prev].slice(0, 50)); // keep last 50
        } else if (data.type === "error") {
          setIsStreaming(false);
          // Remove any dangling streaming placeholder on error
          setMessages((prev) => prev.filter((m) => m.id !== STREAMING_PLACEHOLDER_ID));
        }
      } catch {
        // ignore malformed frames
      }
    };

    ws.onerror = () => {
      if (!mountedRef.current) return;
      setStatus("error");
      setIsStreaming(false);
    };

    ws.onclose = () => {
      if (!mountedRef.current) return;
      setStatus("disconnected");
      setIsStreaming(false);
      wsRef.current = null;

      // Exponential backoff reconnect
      reconnectTimerRef.current = setTimeout(() => {
        reconnectDelayRef.current = Math.min(reconnectDelayRef.current * 2, MAX_RECONNECT_DELAY_MS);
        connect();
      }, reconnectDelayRef.current);
    };
  }, [conversationId, sessionToken]);

  // Effect 2: open WebSocket only after history has been loaded and token is available.
  // sessionToken is intentionally omitted from the dep array: `connect` is a useCallback
  // that already captures sessionToken, so when the token changes connect gets a new
  // reference and this effect re-fires automatically. Adding sessionToken directly would
  // change the array size between renders (HMR issue) without adding correctness.
  // biome-ignore lint/correctness/useExhaustiveDependencies: see comment above
  useEffect(() => {
    if (!historyLoaded || !sessionToken) return;

    connect();

    return () => {
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
      }
      wsRef.current?.close();
    };
  }, [historyLoaded, connect]);

  const send = useCallback((content: string) => {
    if (!content.trim()) return;

    // Optimistic update — show user message immediately
    setMessages((prev) => [
      ...prev,
      { id: crypto.randomUUID(), role: "user", content, pending: true },
    ]);

    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "message", content }));
    }
  }, []);

  const clearDebugFrames = useCallback(() => setDebugFrames([]), []);

  return {
    messages,
    setMessages,
    status,
    isStreaming,
    historyLoading,
    send,
    debugFrames,
    clearDebugFrames,
    agentActions,
  };
}
