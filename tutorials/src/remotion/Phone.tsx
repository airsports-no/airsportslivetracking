import type { ReactNode } from "react";
import { interpolate } from "remotion";
import type { TapMark } from "../shared/ad";
import { theme } from "./theme";

// A phone recording drawn as a phone, and the ring where a finger touched it: shared by an advertisement's video scene (AdVideo.tsx) and a
// tutorial's clip (Screen.tsx, showClip).

// Where a finger touched: a ring that closes in on the spot (the approach), then a filled touch and a ripple that spreads and fades.
// White edge under a brand-red ring so that it shows on a red button and on a pale page alike.
export const TapRing = ({ x, y, phase, progress, size }: { x: number; y: number; phase: TapMark["phase"]; progress: number; size: number }) => {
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

// The size of a tap ring for a screen of this size
export const tapRingSize = (box: { w: number; h: number }) => Math.max(box.w, box.h * 0.45) * 0.085;

// The phone: a thin dark bezel, a rounded screen, a soft shadow. `box` is the screen's place in the frame; `enter` (0 to 1) fades and
// raises it into place
export const PhoneBezel = ({ box, enter, children }: { box: { x: number; y: number; w: number; h: number }; enter: number; children: ReactNode }) => {
  const bezel = Math.round(box.h * 0.012) + 6;
  return (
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
      <div style={{ position: "absolute", left: bezel - 2, top: bezel - 2, width: box.w, height: box.h, borderRadius: box.w * 0.12, overflow: "hidden" }}>{children}</div>
    </div>
  );
};

export const phoneEnter = (localMs: number) => interpolate(localMs, [150, 600], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: theme.ease });
