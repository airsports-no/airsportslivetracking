import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Lock, Trash2, Unlock } from 'lucide-react';
import { Timeline as VisTimeline, TimelineOptions, DataItem, DataGroup, moment as visMoment } from 'vis-timeline/standalone';
import { DataSet } from 'vis-data';
import 'vis-timeline/styles/vis-timeline-graph2d.css';
import './Timeline.css';
import { deleteQuestion, hasFlown } from './flightProtection';
import {
    aircraftOrder,
    barLabel,
    barTooltip,
    flightActions,
    getBlockEndTime,
    getBlockStartTime,
    MovedTimes,
    planMove,
    stepSelection,
} from './timelineModel';
import { knownZone, roundToMinute, zoneLabel, zoneMoment } from './timeZone';

export interface MoveRecord {
    from: MovedTimes;
    to: MovedTimes;
}

interface TimelineProps {
    navigationTask: any;
    firstTakeoffTime: Date | null;
    /** Resolves to false if the update was rejected (e.g. server-side validation) so onMove can
        cancel the drag instead of leaving the bar sitting at its unsaved position. `move` is given for a drag:
        the times before and after, so that the page can offer to undo it. */
    onUpdate: (contestantId: number, data: any, move?: MoveRecord) => Promise<boolean>;
    onToggleLock?: (contestantId: number, currentLockState: boolean) => void;
    onDelete?: (contestantId: number) => void;
}

const HOUR_MS = 60 * 60 * 1000;

const Timeline: React.FC<TimelineProps> = ({ navigationTask, firstTakeoffTime, onUpdate, onToggleLock, onDelete }) => {
    const containerRef = useRef<HTMLDivElement>(null);
    const timelineRef = useRef<VisTimeline | null>(null);
    const itemsRef = useRef<DataSet<DataItem> | null>(null);
    const groupsRef = useRef<DataSet<DataGroup> | null>(null);
    const [selectedId, setSelectedId] = useState<number | null>(null);

    const contestantSet = navigationTask?.contestant_set;
    const hasContestants = Boolean(contestantSet?.length);
    const timeZone = knownZone(navigationTask?.time_zone);

    // Hooks must run unconditionally on every render (Rules of Hooks) - an early return based on a prop that changes over
    // the component's lifetime (contestant_set going from empty to populated, or back) changes how many hooks run between
    // renders and crashes the whole subtree. The empty-state message is rendered as an overlay in the JSX below instead,
    // so the container div - and every hook - stays mounted regardless of contestant count.
    const contestants = useMemo(() => {
        if (!contestantSet) return [];
        return [...contestantSet].sort(
            (a: any, b: any) => new Date(a.takeoff_time).getTime() - new Date(b.takeoff_time).getTime(),
        );
    }, [contestantSet]);

    const aircraftGroups = useMemo(
        () =>
            aircraftOrder(contestants).map(({ id }) => ({
                id,
                content: id,
                style: 'font-weight: bold;',
            })),
        [contestants],
    );

    // A contestant "overtakes" another when it takes off later but finishes earlier - i.e. the finish-time order (sorted by
    // takeoff time, which `contestants` already is) has an inversion. Informational only: this never affects `editable`,
    // dragging is never blocked. For each contestant, flag it if either direction of inversion involves it: some contestant
    // departing after it finishes before it (it gets overtaken), or it finishes before some contestant that departed before
    // it (it does the overtaking). Both directions reduce to one O(n) pass using a suffix-min and a prefix-max of finish
    // times, of getBlockEndTime (the end the bar itself uses).
    const overtakeContestantIds = useMemo(() => {
        const n = contestants.length;
        const flagged = new Set<number>();
        if (n < 2) return flagged;
        const finishTimes = contestants.map(getBlockEndTime);
        const suffixMinAfter = new Array<number>(n).fill(Infinity);
        for (let i = n - 2; i >= 0; i--) {
            suffixMinAfter[i] = Math.min(finishTimes[i + 1], suffixMinAfter[i + 1]);
        }
        const prefixMaxBefore = new Array<number>(n).fill(-Infinity);
        for (let i = 1; i < n; i++) {
            prefixMaxBefore[i] = Math.max(finishTimes[i - 1], prefixMaxBefore[i - 1]);
        }
        for (let i = 0; i < n; i++) {
            if (finishTimes[i] > suffixMinAfter[i] || finishTimes[i] < prefixMaxBefore[i]) {
                flagged.add(contestants[i].id);
            }
        }
        return flagged;
    }, [contestants]);

    const timelineItems = useMemo(
        () =>
            contestants.map((contestant: any) => {
                const isCalculatorLocked = hasFlown(contestant);
                const isScheduleLocked = Boolean(contestant.schedule_locked);
                const isLocked = isCalculatorLocked || isScheduleLocked;
                const isOvertaking = overtakeContestantIds.has(contestant.id);
                const hasOverlaps = Boolean(contestant.overlap_warnings && contestant.overlap_warnings.length > 0);

                // Icons are emoji, not inline <svg>: vis-timeline runs item content through an XSS sanitizer whose default tag
                // allowlist does not include svg/path/line, so raw markup leaked through as literal visible text.
                const icons = `${hasOverlaps ? '⚠️ ' : ''}${isOvertaking ? '🔀 ' : ''}${isCalculatorLocked ? '📡 ' : isScheduleLocked ? '🔒 ' : ''}`;
                const notes: string[] = [];
                if (isCalculatorLocked) notes.push('Tracking started. Cannot be moved or removed here.');
                else if (isScheduleLocked) notes.push('Schedule locked.');
                if (hasOverlaps) notes.push('Warning: overlapping contestants detected on this tracker, aircraft or crew.');
                if (isOvertaking) {
                    notes.push(
                        "Note: this contestant's finishing order crosses another contestant's relative to takeoff order (an overtake). Not blocked, just flagged.",
                    );
                }

                // Editable: has flown (calculator started, a track or a score): no moving and no removing here. Schedule locked:
                // fully locked, consistent with "Lock". Unlocked: fully editable.
                let itemEditable: boolean | { remove?: boolean; updateGroup?: boolean; updateTime?: boolean } = true;
                if (isCalculatorLocked) itemEditable = { updateTime: false, remove: false };
                else if (isScheduleLocked) itemEditable = false;

                return {
                    id: contestant.id,
                    group: contestant.team.aeroplane.registration || 'Unknown',
                    start: getBlockStartTime(contestant),
                    end: getBlockEndTime(contestant),
                    content: `${icons}${barLabel(contestant)}`,
                    editable: itemEditable,
                    className: [isLocked ? 'vis-item-locked' : 'vis-item-normal', isOvertaking ? 'vis-item-overtake' : '']
                        .filter(Boolean)
                        .join(' '),
                    title: barTooltip(contestant, timeZone, notes),
                };
            }),
        [contestants, overtakeContestantIds, timeZone],
    );

    // What the vis callbacks need, read when they run (the timeline itself is made once per zone).
    const latest = useRef({ contestants, navigationTask, onUpdate, onToggleLock, onDelete, timeZone, timelineItems, aircraftGroups });
    useEffect(() => {
        latest.current = { contestants, navigationTask, onUpdate, onToggleLock, onDelete, timeZone, timelineItems, aircraftGroups };
    });

    const lastDeleteAsked = useRef<{ id: number; at: number } | null>(null);
    const confirmAndDelete = useCallback((contestantId: number): boolean => {
        const { contestants: all, onDelete: remove, timeZone: zone } = latest.current;
        const contestant = all.find((c: any) => c.id === contestantId);
        // Never a flight that has flown, and always after a question that names the flight. The Delete key reaches both the
        // timeline and the page: one question per press.
        if (!remove || !contestant || hasFlown(contestant)) return false;
        const previous = lastDeleteAsked.current;
        if (previous && previous.id === contestantId && Date.now() - previous.at < 500) return false;
        const confirmed = window.confirm(deleteQuestion(contestant, zone));
        lastDeleteAsked.current = { id: contestantId, at: Date.now() };
        if (!confirmed) return false;
        remove(contestantId);
        return true;
    }, []);

    useEffect(() => {
        if (!containerRef.current) return;

        const items = new DataSet<DataItem>(latest.current.timelineItems);
        const groups = new DataSet<DataGroup>(latest.current.aircraftGroups);
        itemsRef.current = items;
        groupsRef.current = groups;

        const options: TimelineOptions = {
            moveable: true,
            zoomable: true,
            // Every date of the axis, the labels and the tooltips is read in the contest's zone, not the browser's.
            moment: zoneMoment(visMoment, timeZone) as any,
            // Flights of one aircraft that overlap in time are stacked inside its row, not drawn on top of each other.
            stack: true,
            groupHeightMode: 'auto',
            showCurrentTime: true,
            editable: {
                add: false,
                remove: true,
                updateGroup: false,
                updateTime: true,
                overrideItems: false,
            },
            margin: {
                axis: 4,
                item: { horizontal: 0, vertical: 4 },
            },
            orientation: 'top',
            selectable: true,
            multiselect: false,
            minHeight: 240,
            maxHeight: 640,
            // A drag lands on a whole minute.
            snap: (date: Date) => new Date(roundToMinute(date.valueOf())),
            onMove: (item: any, callback: (item: any) => void) => {
                // Find the *original* contestant, not the mutated 'item' vis passes
                const contestant = latest.current.contestants.find((c: any) => c.id === item.id);
                if (!contestant) {
                    callback(null);
                    return;
                }
                const move = planMove(contestant, new Date(item.start).getTime());
                if (!move) {
                    // Back on the minute it was on: nothing to save
                    callback(null);
                    return;
                }
                // Don't move the bar until the server has actually accepted the new times - a rejection (e.g. the
                // stale-absolute-declaration guard) would otherwise leave it sitting at its unsaved position.
                latest.current
                    .onUpdate(item.id, move.to, { from: move.from, to: move.to })
                    .then((success) => callback(success ? item : null));
            },
            onRemove: (item: any, callback: (item: any) => void) => {
                callback(confirmAndDelete(Number(item.id)) ? item : null);
            },
        };

        const timeline = new VisTimeline(containerRef.current, items, groups, options);
        timelineRef.current = timeline;

        timeline.on('doubleClick', (properties) => {
            if (properties.item && latest.current.onToggleLock) {
                const contestant = latest.current.contestants.find((c: any) => c.id === properties.item);
                if (contestant) latest.current.onToggleLock(Number(properties.item), Boolean(contestant.schedule_locked));
            }
        });
        timeline.on('select', (properties) => {
            setSelectedId(properties.items.length > 0 ? Number(properties.items[0]) : null);
        });

        return () => {
            timeline.destroy();
            timelineRef.current = null;
        };
    }, [timeZone, confirmAndDelete]);

    // Panning and zooming are bounded to the task's own start/finish time plus an hour either side: enough slack to see a
    // slightly early or late contestant, not enough to wander off arbitrarily far from the actual event.
    const startTime = navigationTask?.start_time;
    const finishTime = navigationTask?.finish_time;
    useEffect(() => {
        timelineRef.current?.setOptions({
            min: startTime ? new Date(new Date(startTime).getTime() - HOUR_MS) : undefined,
            max: finishTime ? new Date(new Date(finishTime).getTime() + HOUR_MS) : undefined,
        });
    }, [startTime, finishTime, timeZone]);

    // Keep the data in step with the page
    useEffect(() => {
        const items = itemsRef.current;
        const groups = groupsRef.current;
        if (!timelineRef.current || !items || !groups) return;
        const newGroupIds = aircraftGroups.map((g) => g.id);
        groups.remove(groups.getIds().filter((id) => !newGroupIds.includes(String(id))));
        groups.update(aircraftGroups);
        const newItemIds = timelineItems.map((i) => i.id);
        items.remove(items.getIds().filter((id) => !newItemIds.includes(id as number)));
        items.update(timelineItems);
    }, [timelineItems, aircraftGroups, timeZone]);

    // Frames the visible window around "Reschedule From" - deliberately separate from the data sync above and keyed only on
    // firstTakeoffTime: dragging a single contestant (which round-trips through onUpdate and updates the contestants)
    // must not reset whatever zoom/pan the organizer currently has.
    useEffect(() => {
        if (!timelineRef.current || !firstTakeoffTime) return;
        const current = latest.current.contestants;
        const end =
            current.length > 0
                ? new Date(Math.max(...current.map((c: any) => new Date(c.finished_by_time).getTime())) + 2 * HOUR_MS)
                : new Date(firstTakeoffTime.getTime() + 4 * HOUR_MS);
        timelineRef.current.setWindow(firstTakeoffTime, end, { animation: false });
    }, [firstTakeoffTime, timeZone]);

    // The offset of the zone on the day the task starts (it can change during the task: the label is the zone's name)
    const zoneReference = firstTakeoffTime ?? (startTime ? new Date(startTime) : null);

    const selected = contestants.find((c: any) => c.id === selectedId) ?? null;
    const actions = flightActions(selected);

    const select = useCallback((id: number | null) => {
        setSelectedId(id);
        timelineRef.current?.setSelection(id === null ? [] : [id], { focus: false, animation: {} });
    }, []);

    const toggleLock = () => {
        if (selected && actions.canLock && onToggleLock) onToggleLock(selected.id, Boolean(selected.schedule_locked));
    };

    const onKeyDown = (event: React.KeyboardEvent) => {
        // The bars themselves cannot take focus: the timeline as a whole does, and the arrow keys walk through the flights
        if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
            event.preventDefault();
            select(stepSelection(contestants, selectedId, 1));
        } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
            event.preventDefault();
            select(stepSelection(contestants, selectedId, -1));
        } else if (event.key === 'Enter' && selected) {
            event.preventDefault();
            toggleLock();
        } else if ((event.key === 'Delete' || event.key === 'Backspace') && selected && actions.canDelete) {
            event.preventDefault();
            confirmAndDelete(selected.id);
        }
    };

    const selectedName = selected ? barLabel(selected) : null;

    return (
        <div className="w-full">
            <div className="flex flex-wrap items-center gap-2 mb-2" data-testid="timeline-actions">
                <span className="text-sm min-w-0 flex-1" aria-live="polite">
                    {selectedName
                        ? `Selected: ${selectedName}${actions.locked ? ' (locked)' : ''}`
                        : 'Select a flight to lock or delete it.'}
                </span>
                <button
                    type="button"
                    className="btn btn-sm btn-outline gap-1"
                    disabled={!actions.canLock}
                    onClick={toggleLock}
                    title={actions.why || (actions.locked ? 'Unlock the selected flight' : 'Lock the selected flight')}
                >
                    {actions.locked ? <Unlock size={14} /> : <Lock size={14} />}
                    {actions.locked ? 'Unlock' : 'Lock'}
                </button>
                <button
                    type="button"
                    className="btn btn-sm btn-outline btn-error gap-1"
                    disabled={!actions.canDelete}
                    onClick={() => selected && confirmAndDelete(selected.id)}
                    title={actions.canDelete ? 'Delete the selected flight' : actions.why}
                >
                    <Trash2 size={14} />
                    Delete
                </button>
            </div>
            <p className="text-xs opacity-70 mb-1" data-testid="timeline-zone">
                Times in {zoneReference ? zoneLabel(zoneReference, timeZone) : timeZone}
            </p>
            <div className="relative w-full">
                <style>{`
                    .vis-item-locked {
                        background-color: #9ca3af;
                        border-color: #6b7280;
                        color: white;
                        cursor: not-allowed;
                    }
                    .vis-item-normal {
                        background-color: #3b82f6; /* primary */
                        border-color: #2563eb;
                        color: white;
                    }
                    .vis-item .vis-item-content {
                        padding: 2px 5px;
                        overflow: hidden;
                        text-overflow: ellipsis;
                        white-space: nowrap;
                    }
                    .vis-item-overtake {
                        /* Informational only - layers on top of the locked/normal background, never changes editability. */
                        outline: 2px dashed #a855f7;
                        outline-offset: -2px;
                    }
                    .vis-item.vis-selected {
                        background-color: #2563eb;
                        border-color: #1d4ed8;
                        color: white;
                        z-index: 2;
                        box-shadow: 0 0 0 2px #1e3a8a;
                    }
                `}</style>
                {!hasContestants && (
                    <div className="absolute inset-0 z-10 flex items-center justify-center text-center p-4 bg-base-100">
                        No contestants scheduled yet.
                    </div>
                )}
                {/* A wide timeline scrolls inside its card on a phone, not the page */}
                <div className="overflow-x-auto">
                    <div
                        ref={containerRef}
                        className="border border-base-300 rounded-lg bg-base-100 min-w-[560px] focus:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                        style={{ minHeight: 240 }}
                        tabIndex={0}
                        role="group"
                        aria-label="Timeline of the flights. Arrow keys select a flight, Enter locks or unlocks it, Delete removes it."
                        onKeyDown={onKeyDown}
                    />
                </div>
            </div>
        </div>
    );
};

export default Timeline;
