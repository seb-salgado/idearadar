"use client";

// Local to IdeaRadar, re-apply after any `shadcn add --overwrite`:
// - `label` says what is really being done, and it's "Thinking" until there is
//   something to say: the glyph never stands alone. Fluid's
//   own cycles "Thinking, Moonwalking, Planning, Refining".
// - the glyph draws at strokeWidth 1.75, like every icon here, and in 24px
//   instead of 18 or 20.

import { forwardRef, useSyncExternalStore, type HTMLAttributes } from "react";
import { motion, AnimatePresence } from "motion/react";
import { cn } from "@/lib/utils";
import { fontWeights } from "@/lib/font-weight";
import { useSize, typeClass, type SizeVariant } from "@/lib/size-context";

// The glyph is one path morphing circle → infinity → circle → infinity →
// circle. All 3 shapes share the same commands (a move, 4 curves, a close),
// so the morph interpolates point for point. circleA and circleB trace the
// same circle in opposite directions: each pass through the infinity sign
// keeps flowing the same way instead of unwinding.
const circleA =
  "M 12 8 C 14.21 8 16 9.79 16 12 C 16 14.21 14.21 16 12 16 C 9.79 16 8 14.21 8 12 C 8 9.79 9.79 8 12 8 Z";

const infinity =
  "M 12 12 C 14 8.5 19 8.5 19 12 C 19 15.5 14 15.5 12 12 C 10 8.5 5 8.5 5 12 C 5 15.5 10 15.5 12 12 Z";

const circleB =
  "M 12 16 C 14.21 16 16 14.21 16 12 C 16 9.79 14.21 8 12 8 C 9.79 8 8 9.79 8 12 C 8 14.21 9.79 16 12 16 Z";

// Reduced motion changes the markup here, not only the timing. The server
// can't know the setting, so this reads false until hydration is done:
// Motion's useReducedMotion answers in the first client render, which then
// doesn't match the server's HTML.
const REDUCED_MOTION = "(prefers-reduced-motion: reduce)";

function subscribeReducedMotion(onChange: () => void) {
  const query = window.matchMedia?.(REDUCED_MOTION);
  query?.addEventListener("change", onChange);
  return () => query?.removeEventListener("change", onChange);
}

function useHydratedReducedMotion() {
  return useSyncExternalStore(
    subscribeReducedMotion,
    () => window.matchMedia?.(REDUCED_MOTION).matches ?? false,
    () => false
  );
}

interface ThinkingIndicatorProps extends HTMLAttributes<HTMLDivElement> {
  /** Show the morphing circle⇄infinity glyph before the label. Set to `false`
   *  for a text-only indicator (e.g. inline before a streamed reply). */
  showIcon?: boolean;
  /** What is being done right now. @default "Thinking" */
  label?: string;
  /** Step on the size ladder. Wins over the surrounding SizeProvider. */
  size?: SizeVariant;
}

const ThinkingIndicator = forwardRef<HTMLDivElement, ThinkingIndicatorProps>(
  ({ className, showIcon = true, label = "Thinking", size, ...props }, ref) => {
  const compactStep = useSize(size).variant === "compact";
  // Reduced motion drops the glyph morph and the label's slide — a
  // static glyph and label carry the same meaning without the movement.
  const reduceMotion = useHydratedReducedMotion();

  return (
    <div
      ref={ref}
      role="status"
      className={cn("flex items-center gap-2 px-3 py-2", className)}
      {...props}
    >
      <span className="sr-only">{label}</span>
      {showIcon && (
        <motion.svg
          aria-hidden
          width={24}
          height={24}
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth={1.75}
          strokeLinecap="round"
          strokeLinejoin="round"
          className="text-muted-foreground shrink-0"
        >
          {/* 4 equal quarters over 6s, easeInOut, forever. */}
          {reduceMotion ? (
            <path d={infinity} />
          ) : (
            <motion.path
              d={circleA}
              initial={{ d: circleA }}
              animate={{
                d: [circleA, infinity, circleB, infinity, circleA],
              }}
              transition={{
                d: {
                  duration: 6,
                  ease: "easeInOut",
                  repeat: Infinity,
                  times: [0, 0.25, 0.5, 0.75, 1.0],
                },
              }}
            />
          )}
        </motion.svg>
      )}
      {/* The next label rolls in from below as the last one leaves at the top.
          overflow-hidden clips both, like a slot. */}
      {label && (
        <span
          aria-hidden="true"
          className={cn("inline-grid overflow-hidden", typeClass("body", compactStep ? "compact" : "default"))}
          style={{ fontVariationSettings: fontWeights.normal }}
        >
          {reduceMotion ? (
            <span className="col-start-1 row-start-1 shimmer-text">{label}</span>
          ) : (
            <AnimatePresence mode="popLayout" initial={false}>
              <motion.span
                key={label}
                className="col-start-1 row-start-1 shimmer-text whitespace-nowrap"
                initial={{ y: "80%", opacity: 0 }}
                animate={{ y: 0, opacity: 1, transition: { duration: 0.24, ease: [0.4, 0, 0.2, 1] } }}
                exit={{ y: "-80%", opacity: 0, transition: { duration: 0.16, ease: [0.4, 0, 0.2, 1] } }}
              >
                {label}
              </motion.span>
            </AnimatePresence>
          )}
        </span>
      )}
    </div>
  );
});

ThinkingIndicator.displayName = "ThinkingIndicator";

export { ThinkingIndicator };
export type { ThinkingIndicatorProps };
export default ThinkingIndicator;
