import { useState, useEffect, useRef, useMemo } from 'react';
import { TrackPosition } from '../types';
import { ReplaySpan, wholeSpan as wholeSpanOf } from '../utils/replaySpan';

/**
 * The replay's clock. Its span is every contestant's positions, unless `span` narrows it (one contestant's own flight):
 * then playing stops at that span's end and `playbackTimeInfo` is that span; `wholeSpan` is always the full one. The
 * whole span follows the positions (it is not fixed when the replay starts), so clearing the selection returns to the
 * replay of everyone as it is now, not as it was when the page first loaded.
 */
export function usePlayback(
    mode: 'realtime' | 'playback',
    positionsByContestant: Record<number, TrackPosition[]>,
    initialTime?: Date | null,
    initialSpeed?: number,
    initialIsPlaying?: boolean,
    span?: ReplaySpan | null,
) {
    const [playbackSpeed, setPlaybackSpeed] = useState(initialSpeed ?? 1);
    const [isPlaying, setIsPlaying] = useState(initialIsPlaying ?? false);
    const [playbackTime, setPlaybackTime] = useState<Date>(initialTime ?? new Date());
    const playbackTimerRef = useRef<number | null>(null);
    const hasInitializedRef = useRef(false);
    const playbackTimeInfo = useMemo(
        () => (mode === 'playback' ? wholeSpanOf(positionsByContestant) : null),
        [mode, positionsByContestant],
    );
    const activeSpan = span ?? playbackTimeInfo;
    // The span is a new object whenever the positions change: the timer depends on its ends only.
    const spanStart = activeSpan?.start.getTime();
    const spanEnd = activeSpan?.end.getTime();

    // Playback mode setup
    useEffect(() => {
        if (mode === 'playback' && !hasInitializedRef.current) {
            if (playbackTimeInfo) {
                if (!initialTime) {
                    setPlaybackTime(playbackTimeInfo.start);
                } else {
                    setPlaybackTime(initialTime);
                }
                
                if (initialIsPlaying !== undefined) {
                    setIsPlaying(initialIsPlaying);
                }
                
                hasInitializedRef.current = true;
            }
        }
    }, [mode, playbackTimeInfo, initialTime, initialIsPlaying]);

    // Playback timer
    useEffect(() => {
        if (mode !== 'playback' || spanStart === undefined || spanEnd === undefined || !isPlaying) {
            if (playbackTimerRef.current) {
                window.clearInterval(playbackTimerRef.current);
                playbackTimerRef.current = null;
            }
            return;
        }

        const SCREEN_UPDATE_INTERVAL_MS = 50;
        const timeStepMs = playbackSpeed * SCREEN_UPDATE_INTERVAL_MS;

        playbackTimerRef.current = window.setInterval(() => {
            setPlaybackTime(prevTime => {
                const newTime = new Date(prevTime.getTime() + timeStepMs);
                if (newTime.getTime() >= spanEnd) {
                    if(playbackTimerRef.current) clearInterval(playbackTimerRef.current);
                    setIsPlaying(false);
                    return new Date(spanEnd);
                }
                return newTime;
            });
        }, SCREEN_UPDATE_INTERVAL_MS);
        
        return () => {
            if (playbackTimerRef.current) {
                window.clearInterval(playbackTimerRef.current);
                playbackTimerRef.current = null;
            }
        };
    }, [mode, playbackSpeed, spanStart, spanEnd, isPlaying]);

    const handleTimeChange = (time: Date) => {
        setIsPlaying(false);
        setPlaybackTime(time);
    };

    return {
        playbackSpeed,
        setPlaybackSpeed,
        isPlaying,
        setIsPlaying,
        playbackTime,
        setPlaybackTime: handleTimeChange,
        // For moving the clock without stopping it: the clock brought into a new span, a playing replay's own steps.
        moveClockKeepingPlay: setPlaybackTime,
        playbackTimeInfo: activeSpan,
        wholeSpan: playbackTimeInfo,
    };
}
