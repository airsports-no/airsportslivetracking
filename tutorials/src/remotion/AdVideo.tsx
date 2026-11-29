import { linearTiming, TransitionSeries } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { useMemo, type ReactNode } from "react";
import { AbsoluteFill, Audio, Img, interpolate, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import {
  AD_SIZES,
  clipRecording,
  adLayout,
  resolveAd,
  sceneFrames,
  transitionFrames,
  windowAt,
  type Ad,
  type AdLayout,
  type AdShape,
  type ClipScene,
  type EndScene,
  type ResolvedClip,
  type ResolvedScene,
  type TextScene,
} from "../shared/ad";
import type { Edit } from "../shared/edit";
import { isHidden, type Timeline } from "../shared/timeline";
import { brand } from "./brand";
import { Cursor, HighlightBox, lastAtOrBefore } from "./Screen";
import { theme } from "./theme";
import { Rule, useEntrance, Wordmark } from "./TutorialVideo";

// One advertisement in one shape (ads/<name>.ts, see shared/ad.ts): text cards, stretches of recordings framed for the
// shape, and a closing card, cut or cross-faded, over the brand's music at full level. No header, chapter banners or
// captions. Sizes and the safe area come from adLayout(shape).

export type AdProps = {
  name: string;
  shape: AdShape;
  ad: Ad;
  // The recordings the clips name (public/recordings/<name>/timeline.json), loaded by the composition
  timelines: Record<string, Timeline>;
};

const clamp01 = (value: number) => Math.min(1, Math.max(0, value));

export const AdVideo = ({ shape, ad, timelines }: AdProps) => {
  const { fps } = useVideoConfig();
  const layout = adLayout(shape);
  const edits = useMemo(() => new Map<string, Edit>(), [timelines]);
  const resolved = useMemo(() => resolveAd(ad, timelines, shape, edits), [ad, timelines, shape, edits]);
  const fadeFrames = transitionFrames(resolved, fps);
  const children: ReactNode[] = [];
  for (const item of resolved.scenes) {
    const fades = item.index > 0 && item.transition === "fade";
    if (fades) {
      children.push(
        <TransitionSeries.Transition key={`t${item.index}`} presentation={fade()} timing={linearTiming({ durationInFrames: fadeFrames })} />,
      );
    }
    children.push(
      <TransitionSeries.Sequence key={`s${item.index}`} durationInFrames={sceneFrames(item, fps) + (fades ? fadeFrames : 0)}>
        <SceneView item={item} shape={shape} layout={layout} timelines={timelines} edits={edits} lengthMs={((sceneFrames(item, fps) + (fades ? fadeFrames : 0)) / fps) * 1000} />
      </TransitionSeries.Sequence>,
    );
  }
  return (
    <AbsoluteFill style={{ background: theme.background, fontFamily: theme.font }}>
      <TransitionSeries>{children}</TransitionSeries>
      {ad.music !== false && <Music file={ad.music ?? brand.music.file} />}
    </AbsoluteFill>
  );
};

// The brand's track at full level all through (there is no narration to duck under), fading in and out
const Music = ({ file }: { file: string }) => {
  const { fps, durationInFrames } = useVideoConfig();
  const { levels, startAtMs } = brand.music;
  const totalMs = (durationInFrames / fps) * 1000;
  return (
    <Audio
      src={staticFile(file)}
      volume={(frame) => {
        const t = (frame / fps) * 1000;
        return levels.full * Math.min(clamp01(t / 600), clamp01((totalMs - t) / 1200));
      }}
      loop
      loopVolumeCurveBehavior="extend"
      trimBefore={startAtMs ? Math.round((startAtMs / 1000) * fps) : undefined}
    />
  );
};

const SceneView = ({
  item,
  shape,
  layout,
  timelines,
  edits,
  lengthMs,
}: {
  item: ResolvedScene;
  shape: AdShape;
  layout: AdLayout;
  timelines: Record<string, Timeline>;
  edits: Map<string, Edit>;
  lengthMs: number;
}) => {
  const { scene } = item;
  if (scene.kind === "text") return <TextCard scene={scene} layout={layout} />;
  if (scene.kind === "end") return <EndCard scene={scene} layout={layout} />;
  const recording = clipRecording(scene, shape);
  const timeline = timelines[recording];
  const edit = edits.get(recording);
  if (!timeline || !edit || !item.clip) return null;
  return <ClipView scene={scene} clip={item.clip} shape={shape} layout={layout} timeline={timeline} edit={edit} lengthMs={lengthMs} />;
};

// The safe area as a box to lay text out in
const SafeBox = ({ layout, children, justify = "center" }: { layout: AdLayout; children: ReactNode; justify?: "center" | "flex-end" | "flex-start" }) => (
  <div
    style={{
      position: "absolute",
      top: layout.safe.top,
      bottom: layout.safe.bottom,
      left: layout.safe.left,
      right: layout.safe.right,
      display: "flex",
      flexDirection: "column",
      justifyContent: justify,
    }}
  >
    {children}
  </div>
);

const bigText = (size: number): React.CSSProperties => ({
  color: theme.text,
  fontSize: size,
  fontWeight: 800,
  lineHeight: 1.06,
  letterSpacing: -1,
  textWrap: "balance",
});

const TextCard = ({ scene, layout }: { scene: TextScene; layout: AdLayout }) => (
  <AbsoluteFill style={{ background: theme.background }}>
    <SafeBox layout={layout}>
      <div style={{ ...useEntrance(0), marginBottom: 44 }}>
        <Rule delayMs={80} width={layout.hook * 1.2} />
      </div>
      {scene.lines.map((line, index) => (
        <div
          key={index}
          style={{
            ...useEntrance(120 + index * 160),
            ...bigText(layout.hook),
            marginTop: index > 0 ? 12 : 0,
            color: scene.accent && index === scene.lines.length - 1 ? theme.accent : theme.text,
          }}
        >
          {line}
        </div>
      ))}
      {scene.sub && (
        <div style={{ ...useEntrance(120 + scene.lines.length * 160), color: theme.muted, fontSize: layout.sub, fontWeight: 500, marginTop: 40, lineHeight: 1.25 }}>
          {scene.sub}
        </div>
      )}
    </SafeBox>
  </AbsoluteFill>
);

const EndCard = ({ scene, layout }: { scene: EndScene; layout: AdLayout }) => (
  <AbsoluteFill style={{ background: theme.background }}>
    <SafeBox layout={layout}>
      <div style={useEntrance(0)}>
        <Wordmark height={layout.wordmarkHeight} />
      </div>
      <div style={{ marginTop: 44, marginBottom: 48 }}>
        <Rule delayMs={200} width={layout.hook * 1.2} />
      </div>
      <div style={{ ...useEntrance(350), ...bigText(layout.line) }}>{scene.line}</div>
      {scene.sub && (
        <div style={{ ...useEntrance(600), color: theme.muted, fontSize: layout.sub, fontWeight: 600, marginTop: 36 }}>{scene.sub}</div>
      )}
    </SafeBox>
  </AbsoluteFill>
);

// Reference scale of the tutorial window (the page shown at 1920 wide minus margins over 1440): the cursor and the
// highlight's outline are sized as in the tutorials, relative to how much the page is magnified here
const REFERENCE_SCALE = 1.2;

const ClipView = ({
  scene,
  clip,
  shape,
  layout,
  timeline,
  edit,
  lengthMs,
}: {
  scene: ClipScene;
  clip: ResolvedClip;
  shape: AdShape;
  layout: AdLayout;
  timeline: Timeline;
  edit: Edit;
  lengthMs: number;
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const localMs = (frame / fps) * 1000;
  // Time in the recording's edit (after its cuts), held on the last picture when the scene is longer than the stretch
  const editMs = Math.min(clip.endMs, clip.startMs + localMs * clip.speed);
  const srcMs = edit.toSrc(editMs);
  const { viewport } = timeline;
  const size = AD_SIZES[shape];
  const window = windowAt(scene.focus?.[shape], viewport, size.width / size.height, localMs / lengthMs);
  const scale = size.width / window.width;
  const zoom = scale / REFERENCE_SCALE;
  const shown = lastAtOrBefore(timeline.frames, srcMs) ?? timeline.frames[0];
  const actions = useMemo(
    () => timeline.actions.filter((action) => !isHidden(timeline, action.t)).map((action) => ({ ...action, t: edit.toOut(action.t) })),
    [timeline, edit],
  );
  const text = typeof scene.text === "string" ? { text: scene.text, position: "bottom" as const } : scene.text && { position: "bottom" as const, ...scene.text };
  return (
    <AbsoluteFill style={{ background: "#000", overflow: "hidden" }}>
      <div
        style={{
          position: "absolute",
          width: viewport.width,
          height: viewport.height,
          transformOrigin: "0 0",
          transform: `scale(${scale}) translate(${-(window.cx - window.width / 2)}px, ${-(window.cy - window.height / 2)}px)`,
        }}
      >
        {shown && <Img src={staticFile(shown.file)} style={{ width: viewport.width, height: viewport.height }} />}
        {scene.highlights !== false &&
          timeline.highlights.map((item, index) => (
            <HighlightBox
              key={index}
              box={item.box}
              label={item.label}
              startMs={edit.toOut(item.t)}
              durationMs={edit.toOut(item.t + item.durationMs) - edit.toOut(item.t)}
              outMs={editMs}
              viewportHeight={viewport.height}
              zoom={zoom}
            />
          ))}
        {scene.cursor !== false && <Cursor actions={actions} outMs={editMs} viewport={viewport} zoom={zoom} />}
      </div>
      {text && <ClipText text={text.text} position={text.position} layout={layout} localMs={localMs} />}
    </AbsoluteFill>
  );
};

// A big line over the footage, in the safe area, on a darkening of the edge so it reads on any map
const ClipText = ({ text, position, layout, localMs }: { text: string; position: "top" | "bottom"; layout: AdLayout; localMs: number }) => {
  const top = position === "top";
  const enter = interpolate(localMs, [200, 650], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: theme.ease });
  const edge = top ? layout.safe.top : layout.safe.bottom;
  const scrim = edge + layout.line * 3.2;
  return (
    <>
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          [top ? "top" : "bottom"]: 0,
          height: scrim,
          background: `linear-gradient(to ${top ? "bottom" : "top"}, rgba(10,12,16,0.88) 0%, rgba(10,12,16,0.78) ${(edge / scrim) * 100}%, rgba(10,12,16,0) 100%)`,
          opacity: enter,
        }}
      />
      <div
        style={{
          position: "absolute",
          left: layout.safe.left,
          right: layout.safe.right,
          [top ? "top" : "bottom"]: edge,
          opacity: enter,
          transform: `translateY(${(1 - enter) * (top ? -24 : 24)}px)`,
          ...bigText(layout.line),
          textShadow: "0 4px 28px rgba(0,0,0,0.6)",
        }}
      >
        {text}
      </div>
    </>
  );
};
