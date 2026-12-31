import { useCallback, useEffect, useRef, useState } from 'react';
import type { InningsNumber } from '../types/match';
import { advanceReplay } from '../services/api';
import { errorMessage } from './useAsyncData';

export const REPLAY_SPEEDS = [1, 2, 4] as const;
export type ReplaySpeed = (typeof REPLAY_SPEEDS)[number];

const BASE_TICK_MS = 1400;

export function useReplay(matchId: string, innings: InningsNumber, totalDeliveries: number, initialIndex: number) {
  const [index, setIndex] = useState(initialIndex);
  const [isPlaying, setIsPlaying] = useState(false);
  const [speed, setSpeed] = useState<ReplaySpeed>(1);
  const [error, setError] = useState<string | null>(null);
  const indexRef = useRef(index);

  // Moves run one after another. Overlapping requests would start from the same
  // ball, so quick clicks would be lost or arrive out of order.
  const queueRef = useRef<Promise<void>>(Promise.resolve());
  const waitingRef = useRef(0);

  const moveTo = useCallback(
    (target: (current: number) => number) => {
      waitingRef.current += 1;
      queueRef.current = queueRef.current.then(async () => {
        try {
          setError(null);
          const current = indexRef.current;
          const response = await advanceReplay(matchId, innings, current, target(current) - current);
          indexRef.current = response.ball_index;
          setIndex(response.ball_index);
        } catch (err) {
          setError(errorMessage(err));
          setIsPlaying(false);
        } finally {
          waitingRef.current -= 1;
        }
      });
    },
    [matchId, innings]
  );

  const advanceBy = useCallback((steps: number) => moveTo((current) => current + steps), [moveTo]);

  const seek = useCallback(
    (target: number) => {
      moveTo(() => Math.max(0, Math.min(totalDeliveries, target)));
    },
    [moveTo, totalDeliveries]
  );

  useEffect(() => {
    if (!isPlaying) return;
    const timer = window.setInterval(() => {
      if (indexRef.current >= totalDeliveries) {
        setIsPlaying(false);
        return;
      }
      if (waitingRef.current === 0) advanceBy(1);
    }, BASE_TICK_MS / speed);
    return () => window.clearInterval(timer);
  }, [isPlaying, speed, advanceBy, totalDeliveries]);

  return {
    index,
    isPlaying,
    speed,
    error,
    atStart: index <= 0,
    atEnd: index >= totalDeliveries,
    setSpeed,
    play: () => setIsPlaying(true),
    pause: () => setIsPlaying(false),
    next: () => advanceBy(1),
    previous: () => advanceBy(-1),
    seek,
  };
}
