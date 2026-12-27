import React from 'react';
import { GateResult, ScoreLogEntry } from '../../types';
import { describeQualityLogEntry, isQualityTask, trimmedNumber, TaskScoring } from '../../../../utils/taskScore';
import { isCardEntry } from '../../utils/pokerRun';
import { isGateResultEntry, sequenceBonusEntries } from '../../utils/gateEntries';

interface Props {
    /** The gates the viewer may see, in route order (gate_results). */
    gateResults: GateResult[];
    /** The contestant's log entries with points, for the totals. */
    entries: ScoreLogEntry[];
    timeZone?: string;
    pointsArePenalties: boolean;
    /** How the task's score is made: a quality task's gate points are raw quality points (penalties negative). */
    scoring?: TaskScoring | null;
    onSelect: (result: GateResult) => void;
    /** Contestants to compare with (others who have flown), the one compared now, and the switch. */
    compareOptions?: { id: number; name: string }[];
    compare?: { id: number; name: string; results: GateResult[] } | null;
    onCompare?: (id: number | null) => void;
    /**
     * A poker run: its gates deal cards and have no times, so no gate list, only the value of the hand and the
     * penalties (zones, organiser).
     */
    pokerRun?: boolean;
}

function clock(iso: string | null, timeZone?: string) {
    return iso ? new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone }) : '';
}

/**
 * The debrief's answer to "where did I lose points": one row per gate with its required and actual time, the offset
 * and the points, and above it the totals for gate timing and for everything else (corridor, areas, observations,
 * landing, organizer penalties).
 */
export default function GatesTable({
    gateResults, entries, timeZone, pointsArePenalties, scoring, onSelect, compareOptions = [], compare = null, onCompare,
    pokerRun = false,
}: Props) {
    if (pokerRun) return <PokerTotals entries={entries} pointsArePenalties={pointsArePenalties} />;
    if (gateResults.length === 0) return null;
    const timing = gateResults.reduce((sum, r) => sum + r.points, 0);
    // Where a gate's time does not score (a 2.A1 hidden gate earns its share for being crossed), its points are not
    // gate timing: the total is then the gates' points.
    const gatesLabel = gateResults.every(r => r.time_check) ? 'Gate timing' : 'Gates';
    // Only the gates shown count as gate timing: a hidden gate's points stay in the other penalties, so the two add up
    // to the whole score.
    const shown = new Set(gateResults.map(r => r.gate));
    const inGates = (e: ScoreLogEntry) =>
        shown.has(e.gate) && (isGateResultEntry(e) || e.message.startsWith('missing gate'));
    // The turnpoint hunt's sequence bonus is logged on the last gate, but it is not that gate's: its own row and total.
    const bonusEntries = sequenceBonusEntries(entries);
    const bonus = bonusEntries.reduce((sum, e) => sum + e.points, 0);
    // A measure (2.A3's V, 2.A4's S) is not points of Q: the server turns it into a share of the best flight's. It is
    // shown on its own as the log shows it, a change summed ("V +3") or the last value ("S = 62.4 kt"), never added up.
    const measures = scoring?.score_measures ?? {};
    const isMeasure = (e: ScoreLogEntry) => Boolean(e.score_type && measures[e.score_type]);
    const measureTotals = Object.entries(measures).flatMap(([scoreType, measure]) => {
        const of = entries.filter(e => e.score_type === scoreType);
        if (of.length === 0) return [];
        const points = measure.is_change ? of.reduce((sum, e) => sum + e.points, 0) : of[of.length - 1].points;
        return [{ scoreType, text: describeQualityLogEntry({ points, score_type: scoreType }, scoring).text }];
    });
    const other = entries
        // A percentage penalty is a percentage of the task score, not raw points: it has no place in a sum of them
        .filter(e => !inGates(e) && !bonusEntries.includes(e) && !isMeasure(e) && e.score_kind !== 'percentage_penalty')
        .reduce((sum, e) => sum + e.points, 0);
    const colour = (points: number) =>
        points === 0 ? 'var(--hud-muted)' : (quality ? points < 0 : pointsArePenalties ? points > 0 : points < 0) ? 'var(--hud-red)' : 'var(--hud-ok)';
    const quality = isQualityTask(scoring);
    const signed = (points: number) => quality
        ? `${points > 0 ? '+' : points < 0 ? '\u2212' : ''}${trimmedNumber(Math.abs(points))}`
        : `${points > 0 ? '+' : ''}${points.toFixed(0)}`;
    // "Missed" is said once: in the Actual column, or (side by side, where there is none) in the offset's place.
    const offsetText = (r: GateResult | undefined, sayMissed: boolean) => r?.missed
        ? (sayMissed ? <span style={{ color: 'var(--hud-red)' }}>Missed</span> : null)
        : r?.offset_seconds !== null && r?.offset_seconds !== undefined
            ? <span style={{ color: Math.abs(r.offset_seconds) <= 2 ? 'var(--hud-ok)' : 'var(--hud-warn)' }}>{r.offset_seconds > 0 ? '+' : ''}{r.offset_seconds} s</span>
            : null;
    // A gate that has been crossed or missed shows its points, a zero too; one not reached yet shows none.
    const pointsText = (r: GateResult | undefined) =>
        r && (r.actual !== null || r.missed || r.points !== 0) ? (r.points === 0 ? '0' : signed(r.points)) : '';
    const otherBy = new Map((compare?.results ?? []).map(r => [r.gate, r]));

    return (
        <section className="px-3 pt-2 pb-3 border-b hud-divider" aria-label="Gates">
            <div className="grid grid-cols-2 gap-2 mb-3">
                <div className="rounded-md px-3 py-2" style={{ background: 'var(--hud-raised)' }}>
                    <div className="hud-figure text-2xl" style={{ color: colour(timing) }}>{signed(timing)}</div>
                    <div className="hud-label">{gatesLabel}{quality ? ' (raw points)' : ''}</div>
                </div>
                <div className="rounded-md px-3 py-2" style={{ background: 'var(--hud-raised)' }}>
                    <div className="hud-figure text-2xl" style={{ color: colour(other) }}>{signed(other)}</div>
                    <div className="hud-label">Other penalties{quality ? ' (raw points)' : ''}</div>
                </div>
                {measureTotals.map(({ scoreType, text }) => (
                    <div key={scoreType} className="col-span-2 rounded-md px-3 py-2" style={{ background: 'var(--hud-raised)' }}>
                        <div className="hud-figure text-2xl">{text}</div>
                        <div className="hud-label">Measure, compared with the best flight</div>
                    </div>
                ))}
                {bonusEntries.length > 0 && (
                    <div className="col-span-2 rounded-md px-3 py-2" style={{ background: 'var(--hud-raised)' }}>
                        <div className="hud-figure text-2xl" style={{ color: colour(bonus) }}>{signed(bonus)}</div>
                        <div className="hud-label">Sequence bonus{quality ? ' (raw points)' : ''}</div>
                    </div>
                )}
            </div>
            {onCompare && compareOptions.length > 0 && (
                <label className="flex items-center gap-2 mb-2 hud-label">
                    Compare with
                    <select
                        className="flex-1 min-w-0 rounded-md px-1.5 h-8 text-sm"
                        style={{ background: 'var(--hud-raised)', color: 'var(--hud-text)', border: '1px solid var(--hud-line)' }}
                        value={compare?.id ?? ''}
                        onChange={e => onCompare(e.target.value ? Number(e.target.value) : null)}
                    >
                        <option value="">Nobody</option>
                        {compareOptions.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
                    </select>
                </label>
            )}
            <table className="w-full text-sm" style={{ borderCollapse: 'collapse' }}>
                <thead>
                    {compare ? (
                        // Side by side: this contestant's offset and points, then the compared one's.
                        <tr className="hud-label text-left">
                            <th scope="col" className="font-normal pb-1">Gate</th>
                            <th scope="col" className="font-normal pb-1 text-right">Offset</th>
                            <th scope="col" className="font-normal pb-1 text-right" title={quality ? 'Raw quality points' : undefined}>{quality ? 'Raw' : 'Points'}</th>
                            <th scope="col" className="font-normal pb-1 text-right truncate max-w-[6rem]" title={compare.name}>{compare.name}</th>
                            <th scope="col" className="font-normal pb-1 text-right" title={quality ? 'Raw quality points' : undefined}>{quality ? 'Raw' : 'Points'}</th>
                        </tr>
                    ) : (
                        <tr className="hud-label text-left">
                            <th scope="col" className="font-normal pb-1">Gate</th>
                            <th scope="col" className="font-normal pb-1">Required</th>
                            <th scope="col" className="font-normal pb-1">Actual</th>
                            <th scope="col" className="font-normal pb-1 text-right">Offset</th>
                            <th scope="col" className="font-normal pb-1 text-right" title={quality ? 'Raw quality points' : undefined}>{quality ? 'Raw' : 'Points'}</th>
                        </tr>
                    )}
                </thead>
                <tbody>
                    {gateResults.map((r, i) => (
                        <tr key={`${r.gate}${i}`} className="hud-row" tabIndex={0} role="button" title={`Show ${r.gate} on the map and in the replay`}
                            onClick={() => onSelect(r)}
                            onKeyDown={(ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); onSelect(r); } }}>
                            <td className="py-1 pr-2 font-semibold truncate max-w-[5rem]">{r.gate}</td>
                            {compare ? (
                                <>
                                    <td className="py-1 pr-1 hud-figure text-right">{offsetText(r, true)}</td>
                                    <td className="py-1 pr-2 hud-figure text-right" style={{ color: colour(r.points) }}>{pointsText(r)}</td>
                                    <td className="py-1 pr-1 hud-figure text-right">{offsetText(otherBy.get(r.gate), true)}</td>
                                    <td className="py-1 hud-figure text-right" style={{ color: colour(otherBy.get(r.gate)?.points ?? 0) }}>
                                        {pointsText(otherBy.get(r.gate))}
                                    </td>
                                </>
                            ) : (
                                <>
                                    <td className="py-1 pr-2 hud-figure hud-muted font-semibold">{r.time_check ? clock(r.planned, timeZone) : ''}</td>
                                    <td className="py-1 pr-2 hud-figure font-semibold">
                                        {r.missed ? <span style={{ color: 'var(--hud-red)' }}>Missed</span> : clock(r.actual, timeZone)}
                                    </td>
                                    <td className="py-1 pr-1 hud-figure text-right">{offsetText(r, false)}</td>
                                    <td className="py-1 hud-figure text-right" style={{ color: colour(r.points) }}>{pointsText(r)}</td>
                                </>
                            )}
                        </tr>
                    ))}
                    {bonusEntries.length > 0 && (
                        <tr className="hud-row" title="Flying the whole declared sequence in order">
                            <td className="py-1 pr-2 font-semibold" colSpan={compare ? 2 : 4}>Sequence bonus</td>
                            <td className="py-1 hud-figure text-right" style={{ color: colour(bonus) }}>{signed(bonus)}</td>
                            {compare && <td colSpan={2} />}
                        </tr>
                    )}
                </tbody>
            </table>
        </section>
    );
}

/** A poker run's totals: the value of the hand (the cards' points), and every other penalty. */
function PokerTotals({ entries, pointsArePenalties }: { entries: ScoreLogEntry[]; pointsArePenalties: boolean }) {
    const counted = entries.filter(e => e.score_kind !== 'percentage_penalty');
    const hand = counted.filter(isCardEntry).reduce((sum, e) => sum + e.points, 0);
    const penalties = counted.filter(e => !isCardEntry(e)).reduce((sum, e) => sum + e.points, 0);
    const signed = (points: number) => `${points > 0 ? '+' : ''}${points.toFixed(0)}`;
    // The hand is never a penalty; the other points are penalties when they make the score worse.
    const penaltyColour = (points: number) =>
        points === 0 ? 'var(--hud-muted)' : (pointsArePenalties ? points > 0 : points < 0) ? 'var(--hud-red)' : 'var(--hud-ok)';
    return (
        <section className="px-3 pt-2 pb-3 border-b hud-divider" aria-label="Hand and penalties">
            <div className="grid grid-cols-2 gap-2">
                <div className="rounded-md px-3 py-2" style={{ background: 'var(--hud-raised)' }}>
                    <div className="hud-figure text-2xl" style={{ color: hand === 0 ? 'var(--hud-muted)' : 'var(--hud-ok)' }}>{signed(hand)}</div>
                    <div className="hud-label">Hand</div>
                </div>
                <div className="rounded-md px-3 py-2" style={{ background: 'var(--hud-raised)' }}>
                    <div className="hud-figure text-2xl" style={{ color: penaltyColour(penalties) }}>{signed(penalties)}</div>
                    <div className="hud-label">Penalties</div>
                </div>
            </div>
        </section>
    );
}
