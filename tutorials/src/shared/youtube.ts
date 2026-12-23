// What a tutorial's upload to YouTube needs beside the video: the chapter list YouTube reads from the description,
// and a description to paste. Pure, so the rules are tested.
//
// YouTube turns timestamps in a description into chapters only when: the first is 0:00, there are at least three, they
// are in ascending order, and every chapter is at least ten seconds long. A list that breaks a rule is ignored as a
// whole, without a message.

export type ChapterMark = { t: number; title: string }; // t in milliseconds from the start of the video

export const YOUTUBE_MIN_CHAPTER_MS = 10_000;
export const YOUTUBE_MIN_CHAPTERS = 3;

/** 0:00, 1:05, 12:34, and 1:02:03 from an hour on: the forms YouTube reads. */
export const youtubeTime = (ms: number): string => {
  const total = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = String(total % 60).padStart(2, "0");
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, "0")}:${seconds}` : `${minutes}:${seconds}`;
};

export type YoutubeChapters = {
  chapters: ChapterMark[];
  /** Chapters of the video that are not in the list because they are shorter than YouTube allows. */
  merged: { title: string; into: string }[];
  /** Why YouTube would not show chapters at all (the list is then still written, for a person to edit). */
  problem: string | null;
};

/**
 * The chapters YouTube will accept, from the video's own ([marks], the first at or after 0) and its length. A first
 * chapter "Introduction" is added at 0:00 when the video's first chapter starts later. A chapter shorter than ten
 * seconds, by whole seconds as YouTube reads them, is joined to the one before it: its marker is left out.
 */
export const youtubeChapters = (marks: ChapterMark[], durationMs: number, introduction = "Introduction"): YoutubeChapters => {
  const whole = (ms: number) => Math.floor(ms / 1000) * 1000;
  const ordered = [...marks].sort((a, b) => a.t - b.t).map((mark) => ({ t: whole(mark.t), title: mark.title.trim() }));
  const all: ChapterMark[] = ordered.length > 0 && ordered[0].t === 0 ? ordered : [{ t: 0, title: introduction }, ...ordered];
  const kept: ChapterMark[] = [];
  const merged: { title: string; into: string }[] = [];
  all.forEach((chapter, index) => {
    const end = index + 1 < all.length ? all[index + 1].t : whole(durationMs);
    const previous = kept[kept.length - 1];
    if (previous && end - chapter.t < YOUTUBE_MIN_CHAPTER_MS) {
      merged.push({ title: chapter.title, into: previous.title });
      return;
    }
    // A chapter that starts less than ten seconds after the one kept before it would make THAT one too short
    if (previous && chapter.t - previous.t < YOUTUBE_MIN_CHAPTER_MS) {
      merged.push({ title: chapter.title, into: previous.title });
      return;
    }
    kept.push(chapter);
  });
  const problem =
    kept.length < YOUTUBE_MIN_CHAPTERS
      ? `YouTube shows chapters only from ${YOUTUBE_MIN_CHAPTERS} of at least ten seconds; this video has ${kept.length}`
      : null;
  return { chapters: kept, merged, problem };
};

export const chapterLines = (chapters: ChapterMark[]): string[] =>
  chapters.map((chapter) => `${youtubeTime(chapter.t)} ${chapter.title}`);

export const YOUTUBE_TITLE_MAX = 100;

/** The title for the upload: the one the script gives, otherwise "<title> | <series or the product's name>". */
export const uploadTitle = (input: { title: string; series?: string; videoTitle?: string }, product: string): string =>
  (input.videoTitle ?? `${input.title} | ${input.series ? `${input.series}, ${product}` : product}`).trim();

/** An address for a description: a path of the application ("/routeeditor/") or a whole address, always https. */
export const uploadAddress = (url: string, appHost: string): string => {
  const value = url.trim();
  if (value.startsWith("/")) return `https://${appHost}${value}`;
  return /^https?:\/\//.test(value) ? value : `https://${value}`;
};

/** What is wrong with an address that would go into a public description; null when it is fine. */
export const addressProblem = (address: string, allowedHosts: string[]): string | null => {
  let host: string;
  try {
    host = new URL(address).hostname;
  } catch {
    return `"${address}" is not an address`;
  }
  if (address.startsWith("http://")) return `${address} is not https`;
  if (!allowedHosts.some((allowed) => host === allowed || host.endsWith(`.${allowed}`))) {
    return `${address} is not on ${allowedHosts.join(" or ")} (a local or test address must not go into a public description)`;
  }
  return null;
};

export type UploadLink = { label: string; url: string };

export type YoutubeDescriptionInput = {
  /** What the video is about: the script's description (one or more paragraphs), or its subtitle. */
  text: string | string[];
  /** What the viewer will learn, as short points. */
  learn?: string[];
  chapters: ChapterMark[];
  /** The pages the video is about. */
  links: UploadLink[];
  /** Where to go from here, the same for every video. */
  general: UploadLink[];
  product: string;
};

/**
 * The description to paste into YouTube: what the video is about (paragraphs), what the viewer will learn (points),
 * the chapters, the pages it is about, where to go next. Plain text: YouTube shows no markup.
 */
export const youtubeDescription = ({ text, learn = [], chapters, links, general, product }: YoutubeDescriptionInput): string => {
  const paragraphs = (Array.isArray(text) ? text : [text]).map((paragraph) => paragraph.trim()).filter(Boolean);
  const points = learn.map((point) => point.trim()).filter(Boolean);
  const block = (heading: string, rows: UploadLink[]) => (rows.length ? [heading, ...rows.map((row) => `${row.label}: ${row.url}`), ""] : []);
  return [
    ...paragraphs.flatMap((paragraph) => [paragraph, ""]),
    ...(points.length ? ["What you will learn", ...points.map((point) => `- ${point}`), ""] : []),
    ...(chapters.length ? ["Chapters", ...chapterLines(chapters), ""] : []),
    ...block("In this video", links),
    ...block(product, general),
  ].join("\n");
};
