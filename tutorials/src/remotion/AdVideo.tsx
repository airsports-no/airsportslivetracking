import { linearTiming, TransitionSeries } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { useMemo, type ReactNode } from "react";
import { AbsoluteFill, Audio, Img, interpolate, OffthreadVideo, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import {
  AD_SIZES,
  clipRecording,
  adLayout,
  resolveAd,
  sceneFrames,
  transitionFrames,
  windowAt,
  MEDIA_DIR,
  phoneVolume,
  tapMarks,
  tapPosition,
  videoFor,
  type Ad,
  type MediaInfo,
  type VideoScene,
  type AdLayout,
  type AdShape,
  type ClipScene,
  type EndScene,
  type ResolvedClip,
  type ResolvedScene,
  type TextScene,
  endSub,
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
  // The video files the video scenes name (public/media/<file>): their size and length, read by the composition
  media?: Record<string, MediaInfo>;
};

const clamp01 = (value: number) => Math.min(1, Math.max(0, value));

export const AdVideo = ({ shape, ad, timelines, media = {} }: AdProps) => {
  const { fps } = useVideoConfig();
  const layout = adLayout(shape);
  const edits = useMemo(() => new Map<string, Edit>(), [timelines]);
  const resolved = useMemo(() => resolveAd(ad, timelines, shape, edits, media), [ad, timelines, shape, edits, media]);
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
        <SceneView item={item} shape={shape} layout={layout} timelines={timelines} media={media} edits={edits} lengthMs={((sceneFrames(item, fps) + (fades ? fadeFrames : 0)) / fps) * 1000} />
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
  media,
  edits,
  lengthMs,
}: {
  item: ResolvedScene;
  shape: AdShape;
  layout: AdLayout;
  timelines: Record<string, Timeline>;
  media: Record<string, MediaInfo>;
  edits: Map<string, Edit>;
  lengthMs: number;
}) => {
  const { scene } = item;
  if (scene.kind === "text") return <TextCard scene={scene} layout={layout} />;
  if (scene.kind === "end") return <EndCard scene={scene} layout={layout} />;
  if (scene.kind === "video") return <VideoView scene={scene} item={item} shape={shape} layout={layout} media={media} lengthMs={lengthMs} />;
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
      <div style={{ ...useEntrance(600), color: theme.muted, fontSize: layout.sub, fontWeight: 600, marginTop: 36 }}>{endSub(scene)}</div>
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
  const shapeText = scene.textFor?.[shape] ?? scene.text;
  const text = typeof shapeText === "string" ? { text: shapeText, position: "bottom" as const, side: undefined } : shapeText && { position: "bottom" as const, side: undefined, ...shapeText };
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
      {text && <ClipText text={text.text} position={text.position} side={text.side} layout={layout} localMs={localMs} />}
    </AbsoluteFill>
  );
};

// A big line over the footage, in the safe area, on a darkening of the edge so it reads on any map
const ClipText = ({ text, position, side, layout, localMs }: { text: string; position: "top" | "bottom"; side?: "left" | "right"; layout: AdLayout; localMs: number }) => {
  const top = position === "top";
  const enter = interpolate(localMs, [200, 650], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: theme.ease });
  const edge = top ? layout.safe.top : layout.safe.bottom;
  const scrim = edge + layout.line * 3.2;
  return (
    <>
      <div
        style={{
          position: "absolute",
          left: side === "right" ? layout.width / 2 : 0,
          right: side === "left" ? layout.width / 2 : 0,
          [top ? "top" : "bottom"]: 0,
          height: scrim,
          background: `linear-gradient(to ${top ? "bottom" : "top"}, rgba(10,12,16,0.88) 0%, rgba(10,12,16,0.78) ${(edge / scrim) * 100}%, rgba(10,12,16,0) 100%)`,
          opacity: enter,
        }}
      />
      <div
        style={{
          position: "absolute",
          left: side === "right" ? layout.width / 2 + 24 : layout.safe.left,
          right: side === "left" ? layout.width / 2 + 24 : layout.safe.right,
          [top ? "top" : "bottom"]: edge,
          opacity: enter,
          transform: `translateY(${(1 - enter) * (top ? -24 : 24)}px)`,
          ...bigText(layout.line),
          whiteSpace: "pre-line",
          textShadow: "0 4px 28px rgba(0,0,0,0.6)",
        }}
      >
        {text}
      </div>
    </>
  );
};

// ---- a video file from elsewhere ---------------------------------------------------------------------------------

// Where a phone recording sits in a shape (the screen's box in the frame, px) and the box its text has. The phone is
// nearly the height of the vertical frame with the text above it; beside the text in wide; below the text in square.
const phoneBox = (shape: AdShape, layout: AdLayout, aspect: number) => {
  const { width, height } = layout;
  const place = (h: number, y: number, x?: number) => {
    const w = Math.round(h * aspect);
    return { x: x ?? Math.round((width - w) / 2), y, w, h };
  };
  if (shape === "vertical") {
    const screen = place(1380, 500);
    return { screen, text: { left: layout.safe.left, top: layout.safe.top, width: width - layout.safe.left - layout.safe.right, height: screen.y - layout.safe.top - 30, align: "flex-start" as const } };
  }
  if (shape === "square" && aspect > 0.6) {
    // A screen cropped by a focus is wide for a phone: it goes BELOW the text (two lines) so that the text does not wrap in a narrow column
    const textHeight = Math.round(layout.line * 1.06 * 2) + 16;
    const h = height - layout.safe.top - layout.safe.bottom - textHeight - 24;
    const screen = place(h, layout.safe.top + textHeight + 24);
    return { screen, text: { left: layout.safe.left, top: layout.safe.top, width: width - layout.safe.left - layout.safe.right, height: textHeight, align: "flex-start" as const } };
  }
  if (shape === "square") {
    // Beside the text, as in wide: the phone fills the height (the stacked layout left it 716 px high)
    const h = 900;
    const w = Math.round(h * aspect);
    const screen = place(h, Math.round((height - h) / 2), width - layout.safe.right - w);
    return { screen, text: { left: layout.safe.left, top: layout.safe.top, width: screen.x - layout.safe.left - 24, height: height - layout.safe.top - layout.safe.bottom, align: "center" as const } };
  }
  const h = 900;
  const w = Math.round(h * aspect);
  const screen = place(h, Math.round((height - h) / 2), width - layout.safe.right - 80 - w);
  return { screen, text: { left: layout.safe.left, top: layout.safe.top, width: screen.x - layout.safe.left - 70, height: height - layout.safe.top - layout.safe.bottom, align: "center" as const } };
};

// Where a finger touched: a ring that closes in on the spot (the approach), then a filled touch and a ripple that spreads and fades.
// White edge under a brand-red ring so that it shows on a red button and on a pale page alike.
const TapRing = ({ x, y, phase, progress, size }: { x: number; y: number; phase: "approach" | "ripple"; progress: number; size: number }) => {
  const stroke = Math.max(5, size * 0.12);
  const approach = phase === "approach";
  const radius = approach ? size * (2.4 - 1.4 * (1 - Math.pow(1 - progress, 3))) : size * (1 + 0.9 * progress);
  const opacity = approach ? 0.35 + 0.65 * progress : 1 - progress;
  const ring = (r: number, o: number, width: number): React.CSSProperties => ({
    position: "absolute",
    left: x - r,
    top: y - r,
    width: 2 * r,
    height: 2 * r,
    borderRadius: "50%",
    boxSizing: "border-box",
    border: `${width}px solid ${theme.accent}`,
    boxShadow: `0 0 0 ${Math.max(2, width * 0.35)}px rgba(255,255,255,${0.9 * o}), inset 0 0 0 ${Math.max(2, width * 0.35)}px rgba(255,255,255,${0.9 * o})`,
    opacity: o,
    pointerEvents: "none",
  });
  return (
    <>
      <div style={ring(radius, opacity, stroke)} />
      {!approach && (
        <div
          style={{
            position: "absolute",
            left: x - size * 0.55,
            top: y - size * 0.55,
            width: size * 1.1,
            height: size * 1.1,
            borderRadius: "50%",
            background: theme.accent,
            border: `${Math.max(3, size * 0.07)}px solid #fff`,
            boxSizing: "border-box",
            opacity: 0.85 * (1 - progress * progress),
            transform: `scale(${1 - 0.25 * Math.min(1, progress * 3)})`,
          }}
        />
      )}
    </>
  );
};

const VideoView = ({
  scene,
  item,
  shape,
  layout,
  media,
  lengthMs,
}: {
  scene: VideoScene;
  item: ResolvedScene;
  shape: AdShape;
  layout: AdLayout;
  media: Record<string, MediaInfo>;
  lengthMs: number;
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const localMs = (frame / fps) * 1000;
  const mine = videoFor(scene, shape);
  const info = media[mine.file];
  if (!info || !item.video) return null;
  const size = AD_SIZES[shape];
  const phone = mine.frame === "phone";
  const shapeText = scene.textFor?.[shape] ?? scene.text;
  const text = typeof shapeText === "string" ? { text: shapeText, position: "bottom" as const, side: undefined } : shapeText && { position: "bottom" as const, side: undefined, ...shapeText };
  // In wide and square the phone's screen may be CROPPED by the focus (a part of the screen, magnified, in a box of that part's
  // proportions): the first rectangle of the focus gives the box its shape, so the app's text is readable at phone size
  const focusMove = mine.focus?.[shape];
  const firstFocus = Array.isArray(focusMove) ? focusMove[0] : focusMove;
  const phoneAspect = info.width / info.height;
  const boxAspect = phone && shape !== "vertical" && firstFocus && !firstFocus.px ? (firstFocus.width * info.width) / (firstFocus.height * info.height) : phoneAspect;
  const placed = phone ? phoneBox(shape, layout, boxAspect) : undefined;
  const box = placed?.screen ?? { x: 0, y: 0, w: size.width, h: size.height };
  const window = windowAt(mine.focus?.[shape], info, box.w / box.h, localMs / lengthMs);
  const scale = box.w / window.width;
  const volume = phoneVolume(scene.audio);
  const marks = tapMarks(mine.taps, item.video.from + (localMs / 1000) * item.video.speed);
  const picture = (
    <div style={{ position: "absolute", left: 0, top: 0, width: box.w, height: box.h, overflow: "hidden", background: "#000" }}>
      <div
        style={{
          position: "absolute",
          width: info.width,
          height: info.height,
          transformOrigin: "0 0",
          transform: `scale(${scale}) translate(${-(window.cx - window.width / 2)}px, ${-(window.cy - window.height / 2)}px)`,
        }}
      >
        <OffthreadVideo
          src={staticFile(`${MEDIA_DIR}/${item.video.file}`)}
          trimBefore={Math.round(item.video.from * fps)}
          playbackRate={item.video.speed}
          muted={volume === 0}
          volume={volume}
          style={{ width: info.width, height: info.height }}
        />
      </div>
      {marks.map((mark, index) => {
        const at = tapPosition(mark, info, window, box.w);
        return <TapRing key={index} x={at.x} y={at.y} phase={mark.phase} progress={mark.progress} size={Math.max(box.w, box.h * 0.45) * 0.085} />;
      })}
    </div>
  );
  if (!phone || !placed) {
    return (
      <AbsoluteFill style={{ background: "#000", overflow: "hidden" }}>
        {picture}
        {text && <ClipText text={text.text} position={text.position} side={text.side} layout={layout} localMs={localMs} />}
      </AbsoluteFill>
    );
  }
  // The phone: a thin dark bezel, a rounded screen, a soft shadow, on the brand's background
  const bezel = Math.round(box.h * 0.012) + 6;
  const enter = interpolate(localMs, [150, 600], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: theme.ease });
  const textBox = placed.text;
  return (
    <AbsoluteFill style={{ background: theme.background }}>
      <div
        style={{
          position: "absolute",
          left: box.x - bezel,
          top: box.y - bezel,
          width: box.w + 2 * bezel,
          height: box.h + 2 * bezel,
          borderRadius: box.w * 0.12 + bezel,
          background: "#0b0d12",
          border: "2px solid rgba(255,255,255,0.14)",
          boxShadow: "0 40px 110px rgba(0,0,0,0.65), 0 8px 24px rgba(0,0,0,0.5)",
          opacity: enter,
          transform: `translateY(${(1 - enter) * 30}px)`,
          boxSizing: "border-box",
        }}
      >
        <div style={{ position: "absolute", left: bezel - 2, top: bezel - 2, width: box.w, height: box.h, borderRadius: box.w * 0.12, overflow: "hidden" }}>{picture}</div>
      </div>
      {text && (
        <div style={{ position: "absolute", left: textBox.left, top: textBox.top, width: textBox.width, height: textBox.height, display: "flex", flexDirection: "column", justifyContent: textBox.align }}>
          <div style={{ ...bigText(layout.line), whiteSpace: "pre-line", opacity: enter, transform: `translateY(${(1 - enter) * -20}px)` }}>{text.text}</div>
        </div>
      )}
    </AbsoluteFill>
  );
};
