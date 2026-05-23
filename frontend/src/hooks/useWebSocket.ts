/**
 * WebSocket hook for real-time updates.
 *
 * Provides:
 * - Connection management
 * - Auto-reconnection
 * - Message handling for workflow updates, data changes, and agent actions
 */

import { useState, useEffect, useCallback, useRef } from 'react';

export type WebSocketEventType =
  | 'workflow_update'
  | 'data_change'
  | 'agent_action'
  | 'export_status'
  | 'error';

export type ExportStatus =
  | 'started'
  | 'excel_running'
  | 'excel_done'
  | 'word_running'
  | 'word_done'
  | 'pdf_running'
  | 'pdf_done'
  | 'complete'
  | 'failed';

export interface ExportStatusPayload {
  job_id: string;
  status: ExportStatus;
  step: string;
  progress: number;
  folder_path?: string;
  files?: Array<{ name: string; path: string; file_type?: string; file_size?: number }>;
  error?: string;
}

export interface WebSocketMessage {
  event_type: WebSocketEventType;
  entity_type: string;
  entity_id: string;
  data: Record<string, unknown>;
  timestamp: string;
}

export interface UseWebSocketOptions {
  entrepreneurId?: string;
  businessPlanId?: string;
  sessionId?: string;
  onWorkflowUpdate?: (data: Record<string, unknown>) => void;
  onDataChange?: (entityType: string, entityId: string, data: Record<string, unknown>) => void;
  onAgentAction?: (agentName: string, action: string, data: Record<string, unknown>) => void;
  onExportStatus?: (payload: ExportStatusPayload) => void;
  onError?: (error: string, details?: Record<string, unknown>) => void;
  onConnect?: () => void;
  onDisconnect?: () => void;
}

export interface UseWebSocketReturn {
  isConnected: boolean;
  lastMessage: WebSocketMessage | null;
  error: string | null;
  connect: () => void;
  disconnect: () => void;
  subscribe: (entityType: string, entityId: string) => void;
  unsubscribe: (entityType: string, entityId: string) => void;
}

// Use the page's own origin for the WebSocket (works through Vite's proxy
// AND through any tunnel that proxies WS). VITE_API_URL only overrides if
// you explicitly want a non-default backend.
const WS_BASE_URL = (() => {
  const override = import.meta.env.VITE_API_URL;
  if (override) return override.replace(/^http/, 'ws');
  if (typeof window !== 'undefined') {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${proto}//${window.location.host}`;
  }
  return 'ws://localhost:5174';
})();
const RECONNECT_INTERVAL = 3000;
const MAX_RECONNECT_ATTEMPTS = 5;

export function useWebSocket(options: UseWebSocketOptions = {}): UseWebSocketReturn {
  const {
    entrepreneurId,
    businessPlanId,
    sessionId,
    onWorkflowUpdate,
    onDataChange,
    onAgentAction,
    onExportStatus,
    onError,
    onConnect,
    onDisconnect,
  } = options;

  const [isConnected, setIsConnected] = useState(false);
  const [lastMessage, setLastMessage] = useState<WebSocketMessage | null>(null);
  const [error, setError] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectAttemptsRef = useRef(0);
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout>>();

  const buildUrl = useCallback(() => {
    const params = new URLSearchParams();
    if (entrepreneurId) params.append('entrepreneur_id', entrepreneurId);
    if (businessPlanId) params.append('business_plan_id', businessPlanId);
    if (sessionId) params.append('session_id', sessionId);

    const queryString = params.toString();
    return `${WS_BASE_URL}/api/v1/ws${queryString ? `?${queryString}` : ''}`;
  }, [entrepreneurId, businessPlanId, sessionId]);

  const handleMessage = useCallback(
    (event: MessageEvent) => {
      try {
        const message: WebSocketMessage = JSON.parse(event.data);
        setLastMessage(message);

        switch (message.event_type) {
          case 'workflow_update':
            onWorkflowUpdate?.(message.data);
            break;

          case 'data_change':
            onDataChange?.(message.entity_type, message.entity_id, message.data);
            break;

          case 'agent_action':
            onAgentAction?.(
              message.entity_id,
              message.data.action as string,
              message.data
            );
            break;

          case 'export_status':
            onExportStatus?.(message.data as unknown as ExportStatusPayload);
            break;

          case 'error':
            setError(message.data.message as string);
            onError?.(message.data.message as string, message.data);
            break;
        }
      } catch (e) {
        console.error('Failed to parse WebSocket message:', e);
      }
    },
    [onWorkflowUpdate, onDataChange, onAgentAction, onExportStatus, onError]
  );

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      return;
    }

    const url = buildUrl();
    console.log('Connecting to WebSocket:', url);

    try {
      wsRef.current = new WebSocket(url);

      wsRef.current.onopen = () => {
        console.log('WebSocket connected');
        setIsConnected(true);
        setError(null);
        reconnectAttemptsRef.current = 0;
        onConnect?.();
      };

      wsRef.current.onclose = () => {
        console.log('WebSocket disconnected');
        setIsConnected(false);
        onDisconnect?.();

        // Auto-reconnect
        if (reconnectAttemptsRef.current < MAX_RECONNECT_ATTEMPTS) {
          reconnectAttemptsRef.current += 1;
          console.log(
            `Reconnecting in ${RECONNECT_INTERVAL}ms (attempt ${reconnectAttemptsRef.current}/${MAX_RECONNECT_ATTEMPTS})`
          );
          reconnectTimeoutRef.current = setTimeout(connect, RECONNECT_INTERVAL);
        } else {
          setError('Failed to connect after multiple attempts');
        }
      };

      wsRef.current.onerror = (e) => {
        console.error('WebSocket error:', e);
        setError('WebSocket connection error');
      };

      wsRef.current.onmessage = handleMessage;
    } catch (e) {
      console.error('Failed to create WebSocket:', e);
      setError('Failed to create WebSocket connection');
    }
  }, [buildUrl, handleMessage, onConnect, onDisconnect]);

  const disconnect = useCallback(() => {
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
    }
    reconnectAttemptsRef.current = MAX_RECONNECT_ATTEMPTS; // Prevent auto-reconnect

    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }

    setIsConnected(false);
  }, []);

  const subscribe = useCallback((entityType: string, entityId: string) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({
          type: 'subscribe',
          entity_type: entityType,
          entity_id: entityId,
        })
      );
    }
  }, []);

  const unsubscribe = useCallback((entityType: string, entityId: string) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({
          type: 'unsubscribe',
          entity_type: entityType,
          entity_id: entityId,
        })
      );
    }
  }, []);

  // Connect on mount if we have IDs
  // Note: We intentionally exclude connect/disconnect from deps to prevent reconnection loops
  // These functions use refs internally, so they always have access to latest state
  useEffect(() => {
    if (entrepreneurId || businessPlanId) {
      connect();
    }

    return () => {
      disconnect();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entrepreneurId, businessPlanId]);

  // Ping to keep connection alive
  useEffect(() => {
    if (!isConnected) return;

    const pingInterval = setInterval(() => {
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'ping' }));
      }
    }, 30000);

    return () => clearInterval(pingInterval);
  }, [isConnected]);

  return {
    isConnected,
    lastMessage,
    error,
    connect,
    disconnect,
    subscribe,
    unsubscribe,
  };
}
