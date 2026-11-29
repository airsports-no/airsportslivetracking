import { Composition, getStaticFiles, staticFile, type CalculateMetadataFunction } from "remotion";
import { computeEdit } from "../shared/edit";
import { compositionId, INTRO_MS, OUTRO_MS, TRANSITION_MS, VIDEO } from "../shared/layout";
import type { Timeline } from "../shared/timeline";
import type { Timing, Voice } from "../shared/timing";
import { AD_FPS, AD_SHAPES, AD_SIZES, adCompositionId, adFrames, adMediaFiles, adRecordings, MEDIA_DIR, resolveAd, type Ad, type MediaInfo } from "../shared/ad";
import { AdVideo, type AdProps } from "./AdVideo";
import { TutorialVideo, type TutorialProps } from "./TutorialVideo";

// One composition per recorded tutorial (public/recordings/<name>/timeline.json)
const recorded = getStaticFiles()
  .map((file) => file.name.match(/^recordings\/([^/]+)\/timeline\.json$/)?.[1])
  .filter((name): name is string => Boolean(name));

// The timing files (scripts/<name>.timing.ts) are part of the bundle: Studio shows a change as soon as it is saved
const timingFiles = (
  require as unknown as {
    context: (directory: string, subdirectories: boolean, pattern: RegExp) => {
      keys: () => string[];
      (key: string): { default: Timing };
    };
  }
).context("../../scripts", false, /\.timing\.ts$/);
const timingOf = (name: string): Timing => {
  const key = timingFiles.keys().find((file) => file === `./${name}.timing.ts`);
  return key ? timingFiles(key).default : {};
};

// The advertisements (ads/<name>.ts), one composition per shape
const adFiles = (
  require as unknown as {
    context: (directory: string, subdirectories: boolean, pattern: RegExp) => {
      keys: () => string[];
      (key: string): { default: Ad };
    };
  }
).context("../../ads", false, /^\.\/[^/]+\.ts$/);
const ads = adFiles.keys().map((key) => ({ name: key.replace(/^\.\//, "").replace(/\.ts$/, ""), ad: adFiles(key).default }));

const readVideo = (src: string, name: string) =>
  new Promise<MediaInfo>((resolve, reject) => {
    const element = document.createElement("video");
    element.preload = "metadata";
    element.onloadedmetadata = () => resolve({ width: element.videoWidth, height: element.videoHeight, seconds: element.duration });
    element.onerror = () => reject(new Error(`The video file public/${MEDIA_DIR}/${name} cannot be read`));
    element.src = src;
  });

const calculateAdMetadata: CalculateMetadataFunction<AdProps> = async ({ props }) => {
  const timelines: AdProps["timelines"] = {};
  for (const name of adRecordings(props.ad)) {
    const response = await fetch(staticFile(`recordings/${name}/timeline.json`));
    if (!response.ok) throw new Error(`The ad ${props.name} needs the recording "${name}": npm run record -- ${name}`);
    timelines[name] = await response.json();
  }
  // The video files of video scenes: their size and length, from the files themselves
  const media: Record<string, MediaInfo> = {};
  for (const file of adMediaFiles(props.ad)) media[file] = await readVideo(staticFile(`${MEDIA_DIR}/${file}`), file);
  const resolved = resolveAd(props.ad, timelines, props.shape, undefined, media);
  if (resolved.errors.length) throw new Error(`${props.name}: ${resolved.errors.join("; ")}`);
  return { durationInFrames: Math.max(1, adFrames(resolved, AD_FPS)), props: { ...props, timelines, media } };
};

const calculateMetadata: CalculateMetadataFunction<TutorialProps> = async ({ props }) => {
  const timeline: Timeline = await (await fetch(staticFile(`recordings/${props.name}/timeline.json`))).json();
  // Missing until npm run narrate has made it: the narration is then shown as captions only, with estimated lengths
  const response = await fetch(staticFile(`recordings/${props.name}/voice.json`));
  const voice: Voice = response.ok ? await response.json() : { lines: {} };
  const timing = timingOf(props.name);
  const totalMs = INTRO_MS + computeEdit(timeline, voice, timing).durationMs + OUTRO_MS - 2 * TRANSITION_MS;
  return { durationInFrames: Math.ceil((totalMs / 1000) * VIDEO.fps), props: { ...props, timeline, voice, timing } };
};

export const RemotionRoot = () => (
  <>
    {recorded.map((name) => (
      <Composition
        key={name}
        id={compositionId(name)}
        component={TutorialVideo}
        width={VIDEO.width}
        height={VIDEO.height}
        fps={VIDEO.fps}
        durationInFrames={1}
        defaultProps={{ name } as TutorialProps}
        calculateMetadata={calculateMetadata}
      />
    ))}
    {ads.flatMap(({ name, ad }) =>
      AD_SHAPES.map((shape) => (
        <Composition
          key={`${name}-${shape}`}
          id={adCompositionId(name, shape)}
          component={AdVideo}
          width={AD_SIZES[shape].width}
          height={AD_SIZES[shape].height}
          fps={AD_FPS}
          durationInFrames={1}
          defaultProps={{ name, shape, ad, timelines: {} } as AdProps}
          calculateMetadata={calculateAdMetadata}
        />
      )),
    )}
  </>
);
