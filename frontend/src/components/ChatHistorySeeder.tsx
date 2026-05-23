/**
 * Seeds the CopilotKit agent's message array with a previously-persisted
 * conversation so the user sees ONE unified thread.
 *
 * CopilotChat renders from `agent.messages` (AG-UI HttpAgent), not the
 * CopilotMessagesContext — so we must call `agent.setMessages(...)` on the
 * actual agent instance obtained via `useAgent`.
 *
 * AG-UI Message format (plain object, not a class):
 *   { id, role: 'user' | 'assistant' | 'system' | 'tool', content }
 */

import { useEffect } from 'react';
import { useAgent } from '@copilotkitnext/react';
import type { Message as BPMessage } from '../services/api';

interface Props {
  conversationId: string | null;
  resetToken: number;
  messages: BPMessage[];
}

export function ChatHistorySeeder({ conversationId, resetToken, messages }: Props) {
  // Default agent (matches what App.tsx's EntrepreneurCopilotKit registers as 'default')
  const { agent } = useAgent({ agentId: 'default' }) as any;

  useEffect(() => {
    if (resetToken === 0 && messages.length === 0) return;
    if (!agent || typeof agent.setMessages !== 'function') {
      console.warn('[ChatHistorySeeder] agent.setMessages not available', {
        hasAgent: Boolean(agent),
        agentKeys: agent ? Object.keys(agent) : [],
      });
      return;
    }

    const seeded = messages
      .filter((m) => m.role === 'user' || (m.role === 'assistant' && m.content))
      .map((m) => ({
        id: m.id || `${m.role}-${m.order_index ?? Math.random().toString(36).slice(2)}`,
        role: m.role as 'user' | 'assistant',
        content: m.content || '',
      }));

    const doSeed = (label: string) => {
      try {
        agent.setMessages(seeded);
        console.log(
          `[ChatHistorySeeder:${label}] set ${seeded.length} msgs; agent.messages.length=${agent.messages?.length ?? '?'}`,
        );
      } catch (err) {
        console.warn(`[ChatHistorySeeder:${label}] setMessages threw`, err);
      }
    };

    // Seed now AND again after the agent's connectAgent has had a chance to run.
    doSeed('immediate');
    const t1 = setTimeout(() => doSeed('t+100'), 100);
    const t2 = setTimeout(() => doSeed('t+500'), 500);
    const t3 = setTimeout(() => doSeed('t+1500'), 1500);

    // Diagnostic: poll agent.messages.length to see if/when it's being cleared.
    let ticks = 0;
    const poll = setInterval(() => {
      ticks++;
      console.log(
        `[ChatHistorySeeder:poll#${ticks}] agent.messages.length=${agent.messages?.length ?? '?'}, isRunning=${agent.isRunning}, threadId=${agent.threadId}`,
      );
      if (ticks >= 6) clearInterval(poll);
    }, 500);

    return () => {
      clearTimeout(t1);
      clearTimeout(t2);
      clearTimeout(t3);
      clearInterval(poll);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId, resetToken, agent]);

  return null;
}
