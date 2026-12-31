import { useCallback, useRef, useState } from 'react';
import { askMatchLens, generateCatchUp } from '../services/api';
import type { CatchUpResponse, ChatResponse, InningsNumber } from '../types/match';
import { errorMessage } from './useAsyncData';

export interface ChatMessage {
  id: number;
  role: 'user' | 'assistant';
  text?: string;
  response?: ChatResponse;
  error?: string;
  question?: string;
}

export function useAskMatchLens(matchId: string, innings: InningsNumber, ballIndex: number) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pending, setPending] = useState(false);
  const nextId = useRef(1);

  const send = useCallback(
    async (question: string) => {
      const trimmed = question.trim();
      if (!trimmed || pending) return;

      const userId = nextId.current++;
      const assistantId = nextId.current++;
      setMessages((prev) => [...prev, { id: userId, role: 'user', text: trimmed }]);
      setPending(true);

      try {
        const response = await askMatchLens({
          match_id: matchId,
          question: trimmed,
          ball_index: ballIndex,
          innings,
          conversation_id: null,
        });
        setMessages((prev) => [...prev, { id: assistantId, role: 'assistant', response, question: trimmed }]);
      } catch (err) {
        setMessages((prev) => [
          ...prev,
          { id: assistantId, role: 'assistant', error: errorMessage(err), question: trimmed },
        ]);
      } finally {
        setPending(false);
      }
    },
    [matchId, innings, ballIndex, pending]
  );

  return { messages, pending, send };
}

export type RecapStatus = 'idle' | 'loading' | 'ready' | 'error';

export function useCatchUp(matchId: string, innings: InningsNumber, ballIndex: number, overs: number) {
  const [status, setStatus] = useState<RecapStatus>('idle');
  const [recap, setRecap] = useState<CatchUpResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Only the newest request may update the panel, so a slow reply cannot replace a later choice.
  const requestId = useRef(0);

  const generate = useCallback(async () => {
    const id = ++requestId.current;
    setStatus('loading');
    setError(null);
    try {
      const response = await generateCatchUp({ match_id: matchId, ball_index: ballIndex, innings, overs });
      if (id !== requestId.current) return;
      setRecap(response);
      setStatus('ready');
    } catch (err) {
      if (id !== requestId.current) return;
      setError(errorMessage(err));
      setStatus('error');
    }
  }, [matchId, innings, ballIndex, overs]);

  const reset = useCallback(() => {
    requestId.current += 1;
    setRecap(null);
    setStatus('idle');
    setError(null);
  }, []);

  return { status, recap, error, generate, reset };
}
