// Pure code of `npm run review`: how a video is cut for the reviewer, what the reviewer's answers are made of, and the
// comparison of what it heard with what the narration was supposed to say. Nothing here runs a command or reads a file,
// so it can be tried on its own.

// ---------------------------------------------------------------------------------------------------------------
// Pieces

export type Piece = {
  index: number;
  // Seconds in the video
  start: number;
  end: number;
  // The part of the video this piece answers for: its answers are used only for what lies in [from, to). Pieces overlap,
  // so a sentence at a cut is heard whole by one of them, and counted once.
  from: number;
  to: number;
  // The cut could not be made in a silence between two narration lines (there was none near): a sentence may be cut
  cutInSpeech?: boolean;
};

// Pieces of about `length` seconds, each cut in a silence between two narration lines, never inside a sentence. The silences
// are the gaps between the lines the tool placed itself ([from, to] seconds in the video, at least MIN_SILENCE long): a cut is
// made in the middle of the one nearest to where the piece would end. A piece reaches PIECE_PAD seconds into the silences
// at each end, so the reviewer hears the first and last word whole, and owns only what lies between its cuts.
export const MIN_SILENCE_SECONDS = 0.25;
const PIECE_PAD_SECONDS = 0.1;
export function planPiecesAtSilences(start: number, end: number, length: number, silences: { from: number; to: number }[]): Piece[] {
  const total = end - start;
  if (total <= 0) return [];
  const cuts: { at: number; inSpeech: boolean }[] = [];
  const candidates = silences.filter((silence) => silence.to - silence.from >= MIN_SILENCE_SECONDS && silence.to > start && silence.from < end).map((silence) => ({ at: (silence.from + silence.to) / 2, length: silence.to - silence.from }));
  let cursor = start;
  while (end - cursor > length * 1.3) {
    const target = cursor + length;
    // The silence nearest the target between 60 and 130 percent of the length, preferring a long one when two are alike
    const near = candidates
      .filter((silence) => silence.at > cursor + length * 0.6 && silence.at < cursor + length * 1.3)
      .sort((a, b) => Math.abs(a.at - target) - a.length * 2 - (Math.abs(b.at - target) - b.length * 2))[0];
    cuts.push({ at: near?.at ?? target, inSpeech: !near });
    cursor = cuts[cuts.length - 1].at;
  }
  const bounds = [start, ...cuts.map((cut) => cut.at), end];
  return bounds.slice(0, -1).map((from, index) => ({
    index,
    start: Math.max(start, from - (index === 0 ? 0 : PIECE_PAD_SECONDS)),
    end: Math.min(end, bounds[index + 1] + (index === bounds.length - 2 ? 0 : PIECE_PAD_SECONDS)),
    from,
    to: bounds[index + 1],
    ...(index > 0 && cuts[index - 1].inSpeech || index < cuts.length && cuts[index].inSpeech ? { cutInSpeech: true } : {}),
  }));
}

// Overlapping pieces of `length` seconds covering [start, end]. The last piece is moved back so that it is not a short
// stub (a stub gives the reviewer too little to go on), and ownership is split in the middle of each overlap.
export function planPieces(start: number, end: number, length: number, overlap: number): Piece[] {
  const total = end - start;
  const pieces: Piece[] = [];
  if (total <= 0) return pieces;
  const step = Math.max(1, length - overlap);
  let from = start;
  while (true) {
    let pieceEnd = Math.min(from + length, end);
    // What would follow this piece is only a stub: take it into this piece's end instead
    if (pieceEnd < end && end - (from + step) < overlap + 15) pieceEnd = end;
    // A last piece with little that is new is moved back, so that the reviewer has enough to go on
    const pieceStart = pieceEnd === end && pieceEnd - from < overlap + 15 ? Math.max(start, end - Math.max(length / 2, overlap + 15)) : from;
    pieces.push({ index: pieces.length, start: pieceStart, end: pieceEnd, from: pieceStart, to: pieceEnd });
    if (pieceEnd >= end) break;
    from += step;
  }
  for (let index = 0; index < pieces.length; index++) {
    pieces[index].from = index === 0 ? start : (pieces[index].start + pieces[index - 1].end) / 2;
    pieces[index].to = index === pieces.length - 1 ? end : (pieces[index + 1].start + pieces[index].end) / 2;
  }
  return pieces;
}

// ---------------------------------------------------------------------------------------------------------------
// The reviewer's answer for one piece

export type HeardSentence = { time: number; text: string };
export type Mispronounced = { time: number; word: string; sounded: string };
export type MusicNote = { time: number; note: string };
export type Mismatch = { time: number; kind: "said_before" | "said_after" | "never_shown" | "other"; note: string };
export type PieceAnswer = {
  speechPresent: boolean;
  transcript: HeardSentence[];
  mispronounced: Mispronounced[];
  accent: string;
  musicMasksVoice: boolean;
  musicNotes: MusicNote[];
  mismatches: Mismatch[];
};

// What the reviewer is asked to answer with. Every field is data, never an instruction.
export const ANSWER_SCHEMA = {
  type: "object",
  properties: {
    speech_present: { type: "boolean", description: "Whether anyone speaks in this clip" },
    transcript: {
      type: "array",
      description: "Word for word what you HEAR, one entry per sentence, in order",
      items: {
        type: "object",
        properties: { start_seconds: { type: "number" }, text: { type: "string" } },
        required: ["start_seconds", "text"],
      },
    },
    mispronounced: {
      type: "array",
      description: "Words, codes or names that are pronounced wrongly or unclearly",
      items: {
        type: "object",
        properties: {
          time_seconds: { type: "number" },
          word: { type: "string", description: "The word as it should be" },
          sounded_like: { type: "string", description: "How it actually sounded" },
        },
        required: ["time_seconds", "word", "sounded_like"],
      },
    },
    accent: { type: "string", description: "The accent of the voice, for example British, American, Scottish, neutral" },
    music_masks_voice: { type: "boolean", description: "Whether the music ever makes the voice hard to follow" },
    music_notes: {
      type: "array",
      items: {
        type: "object",
        properties: { time_seconds: { type: "number" }, note: { type: "string" } },
        required: ["time_seconds", "note"],
      },
    },
    mismatches: {
      type: "array",
      description: "Moments where what is said does not match what is shown",
      items: {
        type: "object",
        properties: {
          time_seconds: { type: "number" },
          kind: { type: "string", enum: ["said_before", "said_after", "never_shown"] },
          note: { type: "string", description: "One sentence" },
        },
        required: ["time_seconds", "kind", "note"],
      },
    },
  },
  required: ["speech_present", "transcript", "mispronounced", "accent", "music_masks_voice", "mismatches"],
};

export function reviewPrompt(seconds: number): string {
  return [
    `Open the file clip.mp4 in the current folder and both WATCH and LISTEN to it, from the start to the very end. It is an excerpt of ${seconds.toFixed(0)} seconds of a software tutorial or advertisement video with a synthetic narrator and background music. It may start or end in the middle of a sentence.`,
    `Answer only with the JSON the schema asks for. Times are seconds from the start of THIS clip (0 to ${seconds.toFixed(0)}).`,
    "Rules: report only what you actually hear or see, and never guess. If nobody speaks, set speech_present to false and leave the transcript empty. Do NOT try to read small text on the screen (labels, menus, table cells, numbers on the map): you cannot read it reliably, so say nothing about it.",
    "transcript: word for word what you HEAR (not what you expect), one entry per sentence with the second it starts. Write spoken codes the way they sound.",
    "mispronounced: words, codes or names that are pronounced wrongly or unclearly, with the time and how it sounded. Only when you are sure.",
    "accent: the accent of the voice. music_masks_voice: true only if the music makes the voice hard to follow at some moment, then say when in music_notes.",
    "mismatches: moments where what is said does not match what is shown on the screen: said before it happens (said_before), said after it is gone (said_after), or described but never shown (never_shown). Judge only from large, clearly visible things such as a dialog opening, a page changing, a route being drawn or a map moving; one sentence each, with the time.",
  ].join("\n");
}

const num = (value: unknown): number | undefined => {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  // "1:23" or "83.5"
  if (typeof value === "string") {
    const colon = value.trim().match(/^(\d+):(\d+(?:\.\d+)?)$/);
    if (colon) return Number(colon[1]) * 60 + Number(colon[2]);
    const plain = Number(value);
    if (value.trim() !== "" && Number.isFinite(plain)) return plain;
  }
  return undefined;
};
const text = (value: unknown, max = 600) =>
  typeof value === "string" ? value.replace(/\s+/g, " ").trim().slice(0, max) : "";
const list = (value: unknown): Record<string, unknown>[] =>
  Array.isArray(value) ? value.filter((item): item is Record<string, unknown> => typeof item === "object" && item !== null) : [];

// The reviewer's answer as data: whatever is wrong with it is dropped or fixed, nothing in it is ever run. Times
// outside the clip (a little slack at the end) are dropped and counted.
export function parseAnswer(raw: unknown, clipSeconds: number): { answer: PieceAnswer; dropped: number } {
  const object = typeof raw === "object" && raw !== null ? (raw as Record<string, unknown>) : {};
  let dropped = 0;
  const inside = (time: number | undefined): time is number => {
    if (time === undefined || time < -1 || time > clipSeconds + 2) {
      dropped++;
      return false;
    }
    return true;
  };
  const transcript: HeardSentence[] = [];
  for (const item of list(object.transcript)) {
    const time = num(item.start_seconds);
    const sentence = text(item.text);
    if (sentence && inside(time)) transcript.push({ time: Math.max(0, time), text: sentence });
  }
  transcript.sort((a, b) => a.time - b.time);
  const mispronounced: Mispronounced[] = [];
  for (const item of list(object.mispronounced)) {
    const time = num(item.time_seconds);
    const word = text(item.word, 80);
    if (word && inside(time)) mispronounced.push({ time, word, sounded: text(item.sounded_like, 200) });
  }
  const mismatches: Mismatch[] = [];
  for (const item of list(object.mismatches)) {
    const time = num(item.time_seconds);
    const kind = ["said_before", "said_after", "never_shown"].includes(String(item.kind))
      ? (item.kind as Mismatch["kind"])
      : "other";
    const note = text(item.note, 400);
    if (note && inside(time)) mismatches.push({ time, kind, note });
  }
  const musicNotes: MusicNote[] = [];
  for (const item of list(object.music_notes)) {
    const time = num(item.time_seconds);
    const note = text(item.note, 300);
    if (note && inside(time)) musicNotes.push({ time, note });
  }
  return {
    answer: {
      speechPresent: object.speech_present === true || transcript.length > 0,
      transcript,
      mispronounced,
      accent: text(object.accent, 120),
      musicMasksVoice: object.music_masks_voice === true,
      musicNotes,
      mismatches,
    },
    dropped,
  };
}

// The answers of the pieces as one, in video time: each piece contributes what lies in the part it owns
export function mergeAnswers(parts: { piece: Piece; answer: PieceAnswer }[]) {
  const owns = (piece: Piece, time: number) => time >= piece.from && time < piece.to;
  const transcript: HeardSentence[] = [];
  const mispronounced: Mispronounced[] = [];
  const mismatches: Mismatch[] = [];
  const musicNotes: MusicNote[] = [];
  const accents: string[] = [];
  let musicMasksVoice = false;
  let speechPresent = false;
  for (const { piece, answer } of parts) {
    const place = <T extends { time: number }>(item: T): T => ({ ...item, time: item.time + piece.start });
    for (const item of answer.transcript.map(place)) if (owns(piece, item.time)) transcript.push(item);
    for (const item of answer.mispronounced.map(place)) if (owns(piece, item.time)) mispronounced.push(item);
    for (const item of answer.mismatches.map(place)) if (owns(piece, item.time)) mismatches.push(item);
    for (const item of answer.musicNotes.map(place)) if (owns(piece, item.time)) musicNotes.push(item);
    if (answer.accent) accents.push(answer.accent);
    if (answer.musicMasksVoice) musicMasksVoice = true;
    if (answer.speechPresent) speechPresent = true;
  }
  const byTime = (a: { time: number }, b: { time: number }) => a.time - b.time;
  return {
    transcript: transcript.sort(byTime),
    mispronounced: mispronounced.sort(byTime),
    mismatches: mismatches.sort(byTime),
    musicNotes: musicNotes.sort(byTime),
    accents,
    musicMasksVoice,
    speechPresent,
  };
}

// ---------------------------------------------------------------------------------------------------------------
// Comparing words

// British spellings the narration may use against American ones the transcript may use, and the other way round: both
// are reduced to the British one. Add pairs here when the report shows a spelling that is not a real difference.
export const SPELLING_PAIRS: Record<string, string> = {
  color: "colour",
  colors: "colours",
  colored: "coloured",
  center: "centre",
  centers: "centres",
  centered: "centred",
  meter: "metre",
  meters: "metres",
  kilometer: "kilometre",
  kilometers: "kilometres",
  liter: "litre",
  gray: "grey",
  favorite: "favourite",
  behavior: "behaviour",
  neighbor: "neighbour",
  neighbors: "neighbours",
  honor: "honour",
  labor: "labour",
  harbor: "harbour",
  program: "programme",
  programs: "programmes",
  license: "licence",
  licenses: "licences",
  traveling: "travelling",
  traveled: "travelled",
  canceled: "cancelled",
  canceling: "cancelling",
  labeled: "labelled",
  labeling: "labelling",
  modeled: "modelled",
  fueled: "fuelled",
  tire: "tyre",
  tires: "tyres",
  aluminum: "aluminium",
  catalog: "catalogue",
  dialog: "dialogue",
  dialogs: "dialogues",
  defense: "defence",
  offense: "offence",
  practice: "practise",
  analyze: "analyse",
  analyzed: "analysed",
  analyzing: "analysing",
  ok: "okay",
};
const IZE_EXCEPTIONS = new Set(["size", "sizes", "sized", "sizing", "prize", "prizes", "seize", "seized", "capsize", "resize", "resized", "resizes", "resizing", "citizen", "citizens"]);

export function britishWord(word: string): string {
  if (SPELLING_PAIRS[word]) return SPELLING_PAIRS[word];
  if (IZE_EXCEPTIONS.has(word)) return word;
  // recognize, organized, visualizing, customization, but not size or prize
  const ize = word.match(/^(.{3,}?)iz(e|es|ed|ing|ation|ations|er|ers)$/);
  if (ize) return `${ize[1]}is${ize[2]}`;
  return word;
}

const NUMBER_WORDS = [
  "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
  "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
];
const TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];
const numberWords = (value: number): string[] => {
  if (value < 20) return [NUMBER_WORDS[value]];
  if (value < 100) return value % 10 ? [TENS[Math.floor(value / 10)], NUMBER_WORDS[value % 10]] : [TENS[value / 10]];
  return [String(value)];
};

// Sounds of letters a voice or a transcript writes in different ways
const LETTER_SOUNDS: Record<string, string> = { eh: "a", ay: "a", bee: "b", dee: "d", eff: "f", gee: "g", aitch: "h", jay: "j", kay: "k", ell: "l", em: "m", pee: "p", cue: "q", ess: "s", tee: "t", vee: "v", zed: "z" };

// Words of text as they are compared: pronunciations applied (so the written code and its spoken form come out the same),
// codes and capital letters taken apart into what is said, numbers as words, British spelling, no case or punctuation.
// `pronounce` is the voice's own substitution (pronunciations.json).
export function words(input: string, pronounce: (text: string) => string = (value) => value): string[] {
  let value = pronounce(input);
  value = value.replace(/([0-9])\.([A-Za-z])/g, "$1 point $2").replace(/([A-Za-z])([0-9])/g, "$1 $2").replace(/([0-9])([A-Za-z])/g, "$1 $2");
  // SP, NM, ASLT: capitals that are spelled out
  value = value.replace(/\b[A-Z]{2,5}\b/g, (match) => match.split("").join(" "));
  value = value.toLowerCase().replace(/[’'`]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
  const result: string[] = [];
  for (const token of value.split(" ").filter(Boolean)) {
    if (/^\d+$/.test(token) && Number(token) < 100 && token.length <= 2) result.push(...numberWords(Number(token)));
    else result.push(britishWord(LETTER_SOUNDS[token] ?? token));
  }
  return result;
}

export type Op = { kind: "match" | "sub" | "del" | "ins"; expected?: number; heard?: number };

// The cheapest way to turn the expected words into the heard ones (word-level edit distance) as a list of steps
export function alignWords(expected: string[], heard: string[]): Op[] {
  const n = expected.length;
  const m = heard.length;
  const cost: Uint16Array[] = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = 0; i <= n; i++) cost[i][0] = i;
  for (let j = 0; j <= m; j++) cost[0][j] = j;
  for (let i = 1; i <= n; i++) {
    for (let j = 1; j <= m; j++) {
      cost[i][j] = Math.min(
        cost[i - 1][j - 1] + (expected[i - 1] === heard[j - 1] ? 0 : 1),
        cost[i - 1][j] + 1,
        cost[i][j - 1] + 1,
      );
    }
  }
  const ops: Op[] = [];
  let i = n;
  let j = m;
  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && cost[i][j] === cost[i - 1][j - 1] + (expected[i - 1] === heard[j - 1] ? 0 : 1)) {
      ops.push({ kind: expected[i - 1] === heard[j - 1] ? "match" : "sub", expected: i - 1, heard: j - 1 });
      i--;
      j--;
    } else if (i > 0 && cost[i][j] === cost[i - 1][j] + 1) {
      ops.push({ kind: "del", expected: i - 1 });
      i--;
    } else {
      ops.push({ kind: "ins", heard: j - 1 });
      j--;
    }
  }
  return ops.reverse();
}

// ---------------------------------------------------------------------------------------------------------------
// The narration against the transcript

export type ExpectedLine = {
  // The step that says it ("Chapter #3"), or "subtitle 12" when only the subtitles were available
  step: string;
  // Seconds in the video
  start: number;
  durationSeconds: number;
  // As written (the caption) and as the voice was told to say it
  text: string;
  spoken: string;
  // Where to change it: "scripts/task2.a5.ts:123", "scripts/task2.a5.timing.ts (text of <step>)", ...
  where: string;
  // Whether the answer for this stretch is missing (a piece could not be read)
  unchecked?: boolean;
  // What the edit itself knows about the line (it placed it): said to be an aside, or tied to its actions, each with where the
  // edit saw it and where the sentence says it (seconds in the video)
  aside?: boolean;
  tie?: { actions: { step: string; label: string; seenSeconds: number; targetSeconds: number; offsetSeconds: number; anchor: string; word?: string }[]; nudgeMs: number };
};

// What the edit says about a reviewer's report of words and picture that do not match
export type EditJudgement = { verdict: "agrees" | "not_supported" | "not_checkable"; note: string };

// The reviewer's mismatch against the edit's own numbers (the actions it placed): `actions` are every moment something is
// seen in the video, in seconds
export function judgeMismatch(
  mismatch: { time: number; kind: string },
  line: ExpectedLine | undefined,
  actions: { seconds: number; label: string }[],
  tolerance = 0.5,
): EditJudgement {
  const near = actions.filter((action) => Math.abs(action.seconds - mismatch.time) <= 3);
  if (mismatch.kind === "never_shown") {
    return near.length
      ? { verdict: "not_supported", note: `the timeline has ${near[0].label} at ${clock(near[0].seconds)}` }
      : { verdict: "not_checkable", note: "the edit has no action within 3 s of it; the picture it describes may be something other than an action" };
  }
  const tied = line?.tie?.actions ?? [];
  if (tied.length === 0) {
    return { verdict: "not_checkable", note: line ? "the line is not tied to an action, so the edit has no number for how far its words are from the picture" : "no line at that time" };
  }
  const worst = tied.reduce((a, b) => (Math.abs(a.offsetSeconds) >= Math.abs(b.offsetSeconds) ? a : b));
  const numbers = tied.map((action) => `${action.step} ${action.offsetSeconds >= 0 ? "+" : ""}${action.offsetSeconds.toFixed(1)} s`).join(", ");
  if (Math.abs(worst.offsetSeconds) <= tolerance) return { verdict: "not_supported", note: `the edit has every tied action within ${tolerance} s of its words (${numbers})` };
  // Seen later than said: said before it happens; seen earlier: said after it
  const before = worst.offsetSeconds > 0;
  const kind = mismatch.kind === "said_before" ? "before" : mismatch.kind === "said_after" ? "after" : undefined;
  if (kind === undefined) return { verdict: "not_checkable", note: `the edit measures ${numbers}` };
  return (kind === "before") === before
    ? { verdict: "agrees", note: `the edit measures ${numbers}` }
    : { verdict: "not_supported", note: `the edit measures ${numbers}, the other way round` };
}

export type LineStatus = "as_written" | "heard_differently" | "not_heard" | "unchecked";
export type LineResult = ExpectedLine & {
  status: LineStatus;
  heard: string;
  // "expected words" -> "heard words", each only where they differ
  differences: { expected: string; heard: string }[];
  matchedShare: number;
  // When the line was heard, minus when the video starts it, seconds (positive: later than the picture expects)
  offsetSeconds?: number;
};
export type Extra = { time: number; text: string };

type HeardWord = { word: string; time: number; sentence: number };

// A "heard as written" line needs every word. Fewer than this share of its words: not heard at all.
const NOT_HEARD_BELOW = 0.25;

export function compareNarration(
  lines: ExpectedLine[],
  transcript: HeardSentence[],
  pronounce: (text: string) => string,
): { lines: LineResult[]; extras: Extra[] } {
  // The heard words, with a time each: from the second the sentence starts to the next sentence, in proportion to the letters
  const heard: HeardWord[] = [];
  transcript.forEach((sentence, index) => {
    const tokens = words(sentence.text, pronounce);
    const next = transcript[index + 1]?.time ?? sentence.time + tokens.length * 0.4;
    const span = Math.max(0.5, Math.min(next - sentence.time, tokens.length * 0.6));
    tokens.forEach((word, position) => heard.push({ word, time: sentence.time + (span * position) / Math.max(1, tokens.length), sentence: index }));
  });
  const expectedWords: { word: string; line: number; position: number; count: number }[] = [];
  lines.forEach((line, index) => {
    const tokens = words(line.spoken, pronounce);
    tokens.forEach((word, position) => expectedWords.push({ word, line: index, position, count: tokens.length }));
  });
  const ops = alignWords(expectedWords.map((item) => item.word), heard.map((item) => item.word));

  const perLine = lines.map(() => ({ matched: 0, ops: [] as Op[], first: undefined as HeardWord | undefined, firstExpected: 0 }));
  // Heard words that belong to nobody: between two lines or before the first
  const extraWords: HeardWord[] = [];
  let currentLine = -1;
  for (const op of ops) {
    if (op.expected !== undefined) currentLine = expectedWords[op.expected].line;
    if (op.kind === "ins") {
      // Inside a line if the neighbouring expected words are of the same line, otherwise nobody's
      const next = ops.slice(ops.indexOf(op) + 1).find((other) => other.expected !== undefined);
      const nextLine = next?.expected !== undefined ? expectedWords[next.expected].line : -1;
      if (currentLine >= 0 && currentLine === nextLine) perLine[currentLine].ops.push(op);
      else extraWords.push(heard[op.heard!]);
      continue;
    }
    const line = expectedWords[op.expected!].line;
    perLine[line].ops.push(op);
    if (op.kind === "match") {
      perLine[line].matched++;
      if (!perLine[line].first) {
        perLine[line].first = heard[op.heard!];
        perLine[line].firstExpected = expectedWords[op.expected!].position;
      }
    }
  }

  const results: LineResult[] = lines.map((line, index) => {
    const info = perLine[index];
    const total = expectedWords.filter((item) => item.line === index).length;
    const share = total === 0 ? 1 : info.matched / total;
    const differences: { expected: string; heard: string }[] = [];
    let pending: { expected: string[]; heard: string[] } | null = null;
    const flush = () => {
      if (pending) differences.push({ expected: pending.expected.join(" "), heard: pending.heard.join(" ") });
      pending = null;
    };
    const heardWords: string[] = [];
    for (const op of info.ops) {
      if (op.heard !== undefined) heardWords.push(heard[op.heard].word);
      if (op.kind === "match") {
        flush();
        continue;
      }
      pending ??= { expected: [], heard: [] };
      if (op.expected !== undefined) pending.expected.push(expectedWords[op.expected].word);
      if (op.heard !== undefined) pending.heard.push(heard[op.heard].word);
    }
    flush();
    let status: LineStatus = differences.length === 0 ? "as_written" : share < NOT_HEARD_BELOW ? "not_heard" : "heard_differently";
    if (line.unchecked) status = "unchecked";
    let offset: number | undefined;
    if (info.first && status !== "unchecked" && status !== "not_heard") {
      const expectedTime = line.start + (line.durationSeconds * info.firstExpected) / Math.max(1, total);
      offset = info.first.time - expectedTime;
    }
    return {
      ...line,
      status,
      heard: heardWords.join(" "),
      differences,
      matchedShare: share,
      offsetSeconds: offset,
    };
  });

  // Runs of unexplained heard words are one extra each
  const extras: Extra[] = [];
  let run: HeardWord[] = [];
  const closeRun = () => {
    if (run.length >= 3) extras.push({ time: run[0].time, text: run.map((item) => item.word).join(" ") });
    run = [];
  };
  for (const item of extraWords) {
    if (run.length && (item.sentence !== run[run.length - 1].sentence && item.time - run[run.length - 1].time > 4)) closeRun();
    run.push(item);
  }
  closeRun();
  return { lines: results, extras };
}

// ---------------------------------------------------------------------------------------------------------------
// Text for the report

export const clock = (seconds: number) => {
  const total = Math.max(0, Math.round(seconds * 10) / 10);
  const minutes = Math.floor(total / 60);
  const rest = total - minutes * 60;
  return `${minutes}:${rest < 10 ? "0" : ""}${rest.toFixed(1)}`;
};

// What the reviewer said, as text that cannot be taken for markup or for an instruction: one line, no markup characters
export const quoted = (value: string, max = 400) =>
  `"${value.replace(/\s+/g, " ").replace(/[`<>|\\*_\[\]]/g, " ").trim().slice(0, max)}"`;
