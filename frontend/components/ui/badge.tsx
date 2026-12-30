"use client";

import { forwardRef, type HTMLAttributes } from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";
import { fontWeights } from "@/lib/font-weight";
import { useShape } from "@/lib/shape-context";
import { useSizeVariant } from "@/lib/size-context";

// ---------------------------------------------------------------------------
// Badge is a short label for status, category or metadata, in 3 variants:
//   solid: a light tint of the color behind foreground text.
//   dot:   a neutral outline and foreground text; only the dot is colored.
//   ghost: the dot and its label alone, no outline and no side padding, in
//          the surrounding text color. For rows and tables, where the label
//          lines up with the column and lifts with the row.
// Each color is a single hex. The solid tint is mixed against the page
// background at render time, so the same hex works in light and dark themes.
//   count: (local to IdeaRadar) a number chip beside a label.
// ---------------------------------------------------------------------------

// Tailwind's 500 step for each hue (400 for gray). Text stays on the
// foreground color, except on the colors in tagColors below.
// `accent` is the app's accent (--fluid-accent, #6B97FF without the token),
// for marks like New that should follow the brand color.
const badgeColors = {
  accent: "var(--fluid-accent, #6B97FF)",
  gray: "#a3a3a3",
  red: "#ef4444",
  orange: "#f97316",
  amber: "#f59e0b",
  yellow: "#eab308",
  lime: "#84cc16",
  green: "#22c55e",
  emerald: "#10b981",
  teal: "#14b8a6",
  cyan: "#06b6d4",
  blue: "#3b82f6",
  indigo: "#6366f1",
  violet: "#8b5cf6",
  purple: "#a855f7",
  fuchsia: "#d946ef",
  pink: "#ec4899",
  rose: "#f43f5e",
  // Local to IdeaRadar, re-apply after any `shadcn add --overwrite`: the
  // dusty red of a Low potential.
  clay: "#c9796c",
} as const;

type BadgeColor = keyof typeof badgeColors;

// Local to IdeaRadar, re-apply after any `shadcn add --overwrite`: these
// colors have their own fill and text for light and dark (--tag-* in
// app/colors.css). Every other color keeps Fluid's tint.
const tagColors: ReadonlySet<BadgeColor> = new Set<BadgeColor>(["green", "blue", "amber", "clay"]);

const badgeVariants = cva(
  // Shrinks to its box (a narrow table cell) and ends its label in an
  // ellipsis rather than being cut at the edge.
  // Local to IdeaRadar, re-apply after any `shadcn add --overwrite`:
  // font-normal + the wght axis below pin the label to regular, so a badge
  // inside a semibold header or a lit sidebar row doesn't inherit its
  // weight; capitalize gives every label Title Case, the way the app
  // capitalizes need names, so call sites can pass raw values like "done".
  "inline-flex min-w-0 max-w-full items-center whitespace-nowrap font-normal capitalize",
  {
    variants: {
      variant: {
        solid: "",
        dot: "border border-border text-foreground",
        ghost: "",
        // Local to IdeaRadar, re-apply after any `shadcn add --overwrite`:
        // count is the number chip beside a group, tab or section label
        // (Attio's "Pending actions 13"): a raised fill and a hairline
        // border so it reads on gray header bars, no dot, tabular figures.
        // surface-5 is white in light mode and lighter than the page in dark,
        // where --background is darker than the page and looked like a hole.
        // The fill stays solid, never see-through.
        count: "border border-border bg-surface-5 text-muted-foreground tabular-nums",
      },
      // The two-step size ladder shared by every control: 24px tall by
      // default, 20px compact. The height is fixed rather than padded so the
      // trimmed label below can't shrink the badge.
      size: {
        default: "h-6 px-2.5 text-[length:var(--fs-caption,12px)] leading-[var(--lh-caption,16px)] gap-1.5",
        // Local to IdeaRadar, re-apply after any `shadcn add --overwrite`:
        // compact keeps the default's 12px caption (not the compact step's
        // 11px), since no text in the app goes under 12px.
        compact: "h-5 px-2 text-[length:var(--fs-caption,12px)] leading-[var(--lh-caption,16px)] gap-1",
      },
    },
    // Ghost has nothing to pad away from, so its dot sits on the edge.
    compoundVariants: [{ variant: "ghost", className: "px-0" }],
    defaultVariants: {
      variant: "solid",
      size: "default",
    },
  }
);

// Local to IdeaRadar, re-apply after any `shadcn add --overwrite`: a count is
// a step smaller than a tag, 18px tall with 5px sides, around the same 12px
// number. Its corners are 6px: at 8px a single digit became a circle.
const countBox = "h-[18px] px-[5px] rounded-md";

type BadgeSizeCanonical = "default" | "compact";

/** Public size values: the canonical two-size scale plus the pre-sizes-system
 *  aliases, kept so existing call sites keep compiling. Aliases resolve onto
 *  the canonical ladder (sm → compact; md/lg → default). */
type BadgeSize = BadgeSizeCanonical | "sm" | "md" | "lg";

const legacySizeAliases: Partial<Record<BadgeSize, BadgeSizeCanonical>> = {
  sm: "compact",
  md: "default",
  lg: "default",
};

interface BadgeProps
  extends Omit<HTMLAttributes<HTMLSpanElement>, "color">,
    Omit<VariantProps<typeof badgeVariants>, "size"> {
  color?: BadgeColor;
  /** Omitted, the badge follows the surrounding SizeProvider. Legacy
   *  sm/md/lg values still resolve. */
  size?: BadgeSize;
}

const Badge = forwardRef<HTMLSpanElement, BadgeProps>(
  (
    {
      className,
      variant = "solid",
      size: sizeProp,
      color = "gray",
      children,
      style,
      ...props
    },
    ref
  ) => {
    // Corner radius comes from the shape context (rounded, pill or sharp), so
    // badges follow the rest of the app instead of hard-coding a radius.
    const shape = useShape();
    // Resolve the size: explicit prop (legacy aliases mapped onto the
    // canonical ladder) > surrounding SizeProvider > default.
    const contextSize = useSizeVariant();
    const size: BadgeSizeCanonical = sizeProp
      ? legacySizeAliases[sizeProp] ?? (sizeProp as BadgeSizeCanonical)
      : contextSize === "compact"
        ? "compact"
        : "default";
    const colorValue = badgeColors[color];
    const isSolid = variant === "solid";
    // Local to IdeaRadar: count has no dot and no tint.
    const isCount = variant === "count";
    const dotSize = size === "compact" ? 6 : 7;

    // 15% of the hue laid over whatever is behind the badge, under plain
    // foreground text. Local to IdeaRadar, re-apply after any `shadcn add
    // --overwrite`: Fluid mixes into --background and gives gray --accent,
    // but our pages are painted --surface-2 and up, so in dark mode both came
    // out darker than the page. Gray's text is muted, and the colors in
    // tagColors take their fill and text from app/colors.css.
    const colorStyle = isSolid
      ? tagColors.has(color)
        ? { backgroundColor: `var(--tag-${color})`, color: `var(--tag-${color}-text)` }
        : color === "gray"
        ? { backgroundColor: "color-mix(in srgb, var(--foreground) 8%, transparent)", color: "var(--muted-foreground)" }
        : {
            color: "var(--foreground)",
            backgroundColor: `color-mix(in srgb, ${colorValue} 15%, transparent)`,
          }
      : {};

    // The dot carries the full-strength hex. Gray uses the theme's muted text
    // color instead, so the neutral dot stays visible in both themes.
    const dotColor = color === "gray" ? "var(--muted-foreground)" : colorValue;

    return (
      <span
        ref={ref}
        className={cn(badgeVariants({ variant, size }), shape.item, isCount && countBox, className)}
        style={{ fontVariationSettings: fontWeights.normal, ...colorStyle, ...style }}
        {...props}
      >
        {!isSolid && !isCount && (
          <span
            className="shrink-0 rounded-full"
            style={{
              width: dotSize,
              height: dotSize,
              backgroundColor: dotColor,
            }}
          />
        )}
        {/* text-box needs a block container. The badge root is a flex
            container, so the label gets its own span. Height is fixed (h-*),
            so trimming only recenters the letterforms. */}
        {/* Clipped sideways only (overflow-x: clip keeps the trimmed
            label's descenders, which hidden would cut), so a squeezed badge
            ends in an ellipsis. */}
        <span className="min-w-0 overflow-x-clip text-ellipsis [text-box:trim-both_cap_alphabetic]">{children}</span>
      </span>
    );
  }
);

Badge.displayName = "Badge";

export { Badge, badgeVariants, badgeColors };
export type { BadgeProps, BadgeColor, BadgeSize };
