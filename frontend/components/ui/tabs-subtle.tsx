"use client";

import {
  useRef,
  useState,
  useCallback,
  useEffect,
  useLayoutEffect,
  createContext,
  useContext,
  forwardRef,
  type ReactNode,
  type HTMLAttributes,
  type RefObject,
} from "react";
import { Tabs } from "@base-ui/react/tabs";
import { animate, motion, AnimatePresence, useReducedMotion } from "motion/react";
import type { IconComponent } from "@/lib/icon-context";
import { cn } from "@/lib/utils";
import { FluidHoverHighlight } from "@/components/fluid-hover-highlight";
import { spring } from "@/lib/springs";
import { fontWeights } from "@/lib/font-weight";
import { useShape } from "@/lib/shape-context";
import { SizeProvider, useSize, type SizeVariant } from "@/lib/size-context";
import { useFluidHover } from "@/hooks/use-fluid-hover";

interface TabsSubtleContextValue {
  registerTab: (index: number, element: HTMLElement | null) => void;
  hoveredIndex: number | null;
  selectedIndex: number;
  idPrefix: string | undefined;
  activeLabel: boolean;
  variant: TabsSubtleVariant;
  /** Local to IdeaRadar (line): the selected tab's line. */
  lineRef: RefObject<HTMLSpanElement | null>;
}

// Local to IdeaRadar, re-apply after any `shadcn add --overwrite`:
// `line` draws the tabs as Attio's record tabs (Activity / Emails 73): no
// fill, the selected tab marked by a 2px foreground line along the bottom
// of the tab, laid over the row's own bottom border. The tab is as tall as
// its row, and its label starts on the row's edge: the hover box, 32px tall
// with 10px each side of the label, hangs outside it, as the Findings
// toolbar's do. `pill` is Fluid's original.
type TabsSubtleVariant = "pill" | "line";

const TabsSubtleContext = createContext<TabsSubtleContextValue | null>(null);

function useTabsSubtle() {
  const ctx = useContext(TabsSubtleContext);
  if (!ctx) throw new Error("useTabsSubtle must be used within a TabsSubtle");
  return ctx;
}

interface TabsSubtleProps extends Omit<HTMLAttributes<HTMLDivElement>, "onSelect"> {
  children: ReactNode;
  selectedIndex: number;
  onSelect: (index: number) => void;
  idPrefix?: string;
  /** When true, only the selected tab shows its text label. Requires icons on tabs. */
  activeLabel?: boolean;
  /** Pins the tabs to one step of the size ladder (default 36px, compact
   *  28px — see /docs/sizes). Omitted, they follow the surrounding
   *  SizeProvider. */
  size?: SizeVariant;
  /** Local to IdeaRadar: "line" for underline tabs (see TabsSubtleVariant). */
  variant?: TabsSubtleVariant;
}

const TabsSubtle = forwardRef<HTMLDivElement, TabsSubtleProps>(
  ({ children, selectedIndex, onSelect, idPrefix, activeLabel = false, size, variant = "pill", className, ...props }, ref) => {
    const line = variant === "line";
    const containerRef = useRef<HTMLDivElement>(null);
    const isMouseInside = useRef(false);
    const shape = useShape();

    const {
      activeIndex: hoveredIndex,
      setActiveIndex: setHoveredIndex,
      itemRects: tabRects,
      isMeasured,
      session,
      handlers,
      registerItem,
      measureItems: measureTabs,
    } = useFluidHover(containerRef, { axis: "x" });

    // Track tab elements locally so we can observe their individual resizes
    const tabElementsRef = useRef(new Map<number, HTMLElement>());
    const registerTab = useCallback(
      (index: number, element: HTMLElement | null) => {
        registerItem(index, element);
        if (element) {
          tabElementsRef.current.set(index, element);
        } else {
          tabElementsRef.current.delete(index);
        }
      },
      [registerItem]
    );

    useEffect(() => {
      measureTabs();
    }, [measureTabs, children]);

    // Observe individual tab buttons for resize (label expand/collapse in activeLabel mode)
    useEffect(() => {
      const elements = tabElementsRef.current;
      if (elements.size === 0) return;
      const ro = new ResizeObserver(() => measureTabs());
      elements.forEach((el) => ro.observe(el));
      return () => ro.disconnect();
    }, [measureTabs, children]);

    // Wrap handlers to track isMouseInside
    const handleMouseMove = useCallback(
      (e: React.MouseEvent) => {
        isMouseInside.current = true;
        handlers.onMouseMove(e);
      },
      [handlers]
    );

    const handleMouseLeave = useCallback(() => {
      isMouseInside.current = false;
      handlers.onMouseLeave();
    }, [handlers]);

    const [focusedIndex, setFocusedIndex] = useState<number | null>(null);

    // Local to IdeaRadar (line): the line is part of its tab, so it's in place
    // from the first paint and through any change of size. Only a tab the
    // person picks makes it slide, from where the line was at that moment.
    const lineRef = useRef<HTMLSpanElement>(null);
    const picked = useRef<{ index: number; from: DOMRect } | null>(null);
    const reduceMotion = useReducedMotion();
    useLayoutEffect(() => {
      const pick = picked.current;
      const el = lineRef.current;
      picked.current = null;
      if (!el || pick?.index !== selectedIndex || reduceMotion) return;
      const to = el.getBoundingClientRect();
      if (!to.width) return;
      const x = pick.from.left - to.left;
      const scaleX = pick.from.width / to.width;
      // Set before this frame paints: animate() applies its first keyframe on
      // the next one, which would show the line in its new place for a frame.
      const start = `translateX(${x}px) scaleX(${scaleX})`;
      el.style.transform = start;
      // It waits there while the tab's panel draws, which can take a few frames'
      // time: started before that, the slide was half over when it first showed.
      // One `transform`, not x and scaleX, so the browser runs it by itself.
      let slide: ReturnType<typeof animate> | undefined;
      let frame = requestAnimationFrame(() => {
        frame = requestAnimationFrame(() => {
          slide = animate(el, { transform: [start, "translateX(0px) scaleX(1)"] }, spring.moderate);
          slide.then(() => { el.style.transform = ""; });
        });
      });
      return () => { cancelAnimationFrame(frame); slide?.stop(); };
    }, [selectedIndex]); // eslint-disable-line react-hooks/exhaustive-deps -- only a new tab slides it

    const selectedRect = tabRects[selectedIndex];
    const hoverRect =
      hoveredIndex !== null ? tabRects[hoveredIndex] : null;
    const focusRect = focusedIndex !== null ? tabRects[focusedIndex] : null;
    const isHoveringSelected = hoveredIndex === selectedIndex;
    const isHovering = hoveredIndex !== null && !isHoveringSelected;

    const root = (
      <TabsSubtleContext.Provider
        value={{ registerTab, hoveredIndex, selectedIndex, idPrefix, activeLabel, variant, lineRef }}
      >
        {/* Root is merged into List via `render` so a single <div> is emitted,
            matching the previous DOM structure. Base UI owns role="tablist",
            roving tabindex, and Arrow/Home/End keyboard navigation.
            `activateOnFocus={false}` keeps manual activation: arrows move
            focus, Enter/Space selects. */}
        <Tabs.Root
          value={selectedIndex}
          onValueChange={(value) => {
            if (typeof value !== "number") return;
            const from = lineRef.current?.getBoundingClientRect();
            picked.current = from ? { index: value, from } : null;
            onSelect(value);
          }}
          render={
            <Tabs.List
              activateOnFocus={false}
              ref={(node: HTMLDivElement | null) => {
                containerRef.current = node;
                if (typeof ref === "function") ref(node);
                else if (ref) (ref as React.MutableRefObject<HTMLDivElement | null>).current = node;
              }}
              onMouseMove={handleMouseMove}
              onMouseLeave={handleMouseLeave}
              onFocus={(e: React.FocusEvent<HTMLDivElement>) => {
                const indexAttr = (e.target as HTMLElement)
                  .closest("[data-fluid-hover-index]")
                  ?.getAttribute("data-fluid-hover-index");
                if (indexAttr != null) {
                  const idx = Number(indexAttr);
                  setHoveredIndex(idx);
                  setFocusedIndex(
                    (e.target as HTMLElement).matches(":focus-visible") ? idx : null
                  );
                }
              }}
              onBlur={(e: React.FocusEvent<HTMLDivElement>) => {
                if (containerRef.current?.contains(e.relatedTarget as Node)) return;
                setFocusedIndex(null);
                if (isMouseInside.current) return;
                setHoveredIndex(null);
              }}
              className={cn(
                line
                  ? // Local to IdeaRadar (line): the tabs fill the row's
                    // height, their hover boxes 4px apart and hung 10px
                    // outside the list, so the labels keep the row's edge.
                    // No overflow box, so nothing clips the line laid over
                    // the row's border or a focus ring.
                    "relative flex items-stretch gap-1 -mx-2.5 select-none"
                  : // -mx-1 px-1 / -my-1 py-1 give the 2px-outset focus ring room
                    // to draw without being clipped by overflow-x-auto. The
                    // max-width allows for the negative margins: fit-content
                    // parents size against the margin box (8px narrower than the
                    // border box), so a plain max-w-full would clamp the list 8px
                    // too small and clip the first/last tab's ring.
                    "relative flex items-center select-none overflow-x-auto max-w-[calc(100%_+_8px)] scrollbar-hide -mx-1 px-1 -my-1 py-1",
                className
              )}
              {...props}
            >
              {/* Selected pill (Local to IdeaRadar: none in line mode) */}
              {!line && selectedRect && (
                <motion.div
                  className={cn("absolute bg-active pointer-events-none", shape.bg)}
                  initial={false}
                  animate={{
                    left: selectedRect.left,
                    width: selectedRect.width,
                    top: selectedRect.top,
                    height: selectedRect.height,
                    opacity: isHovering ? 0.8 : 1,
                  }}
                  transition={{
                    ...spring.moderate,
                    opacity: { duration: 0.08 },
                  }}
                />
              )}

              {/* Local to IdeaRadar (line): the hover every other control has,
                  gliding between tabs. As wide as the tab and 32px tall, the
                  box the focus ring draws; none on the selected tab. */}
              {line && (
                <FluidHoverHighlight
                  session={session}
                  rect={isMeasured && hoverRect && !isHoveringSelected
                    ? {
                        left: hoverRect.left,
                        width: hoverRect.width,
                        top: hoverRect.top + (hoverRect.height - 32) / 2,
                        height: 32,
                      }
                    : null}
                  className="rounded-lg"
                />
              )}

              {/* Hover pill */}
              <AnimatePresence>
                {!line && hoverRect && !isHoveringSelected && selectedRect && (
                  <motion.div
                    className={cn("absolute bg-active pointer-events-none", shape.bg)}
                    initial={{
                      left: selectedRect.left,
                      width: selectedRect.width,
                      top: selectedRect.top,
                      height: selectedRect.height,
                      opacity: 0,
                    }}
                    animate={{
                      left: hoverRect.left,
                      width: hoverRect.width,
                      top: hoverRect.top,
                      height: hoverRect.height,
                      opacity: 0.4,
                    }}
                    exit={
                      !isMouseInside.current && selectedRect
                        ? {
                            left: selectedRect.left,
                            width: selectedRect.width,
                            top: selectedRect.top,
                            height: selectedRect.height,
                            opacity: 0,
                            transition: { ...spring.moderate, opacity: { duration: 0.06 } },
                          }
                        : { opacity: 0, transition: spring.fast.exit }
                    }
                    transition={{
                      ...spring.fast,
                      opacity: { duration: 0.08 },
                    }}
                  />
                )}
              </AnimatePresence>

              {/* Focus ring (Local to IdeaRadar: line tabs ring their own label) */}
              <AnimatePresence>
                {!line && focusRect && (
                  <motion.div
                    className={cn("absolute pointer-events-none z-20 border border-[color:var(--focus-ring,#6B97FF)]", shape.focusRing)}
                    initial={false}
                    animate={{
                      left: focusRect.left - 2,
                      top: focusRect.top - 2,
                      width: focusRect.width + 4,
                      height: focusRect.height + 4,
                    }}
                    exit={{ opacity: 0, transition: spring.fast.exit }}
                    transition={{
                      ...spring.fast,
                      opacity: { duration: 0.08 },
                    }}
                  />
                )}
              </AnimatePresence>

              {children}
            </Tabs.List>
          }
        />
      </TabsSubtleContext.Provider>
    );

    // A size prop pins every tab to one ladder step.
    return size ? <SizeProvider size={size}>{root}</SizeProvider> : root;
  }
);

TabsSubtle.displayName = "TabsSubtle";

interface TabsSubtleItemProps extends HTMLAttributes<HTMLButtonElement> {
  icon?: IconComponent;
  label: string;
  index: number;
  /** Local to IdeaRadar, re-apply after any `shadcn add --overwrite`: drawn
   *  after the label, e.g. a count Badge ("Emails 73"). */
  trailing?: ReactNode;
}

const TabsSubtleItem = forwardRef<HTMLButtonElement, TabsSubtleItemProps>(
  ({ icon: Icon, label, index, trailing, className, ...props }, ref) => {
    const internalRef = useRef<HTMLButtonElement | null>(null);
    // The collapsing label animates to a MEASURED layout width, not "auto":
    // framer resolves an "auto" target from the element's *visual*
    // (transformed) size, so under a scaled ancestor (e.g. /demo's card) the
    // spring overshoots to scale-x the real width and snaps when "auto"
    // lands. offsetWidth and ResizeObserver are transform-immune — same
    // setup as the accordions' height animation.
    const [labelWidth, setLabelWidth] = useState<number | null>(null);
    const labelRoRef = useRef<ResizeObserver | null>(null);
    const measureLabel = useCallback((el: HTMLSpanElement | null) => {
      labelRoRef.current?.disconnect();
      labelRoRef.current = null;
      if (!el) return;
      const update = () => setLabelWidth(el.offsetWidth);
      update();
      labelRoRef.current = new ResizeObserver(update);
      labelRoRef.current.observe(el);
    }, []);
    const shape = useShape();
    const sizeClasses = useSize();
    const { registerTab, hoveredIndex, selectedIndex, idPrefix, activeLabel, variant, lineRef } =
      useTabsSubtle();
    const line = variant === "line";

    useEffect(() => {
      registerTab(index, internalRef.current);
      return () => registerTab(index, null);
    }, [index, registerTab]);

    const isSelected = selectedIndex === index;
    const isActive = hoveredIndex === index || isSelected;
    const collapseLabel = activeLabel && !!Icon;
    const showLabel = !collapseLabel || isSelected;

    const labelContent = (
      // Both stacked spans carry the text-box trim so the invisible bold
      // sizer and the visible label keep identical boxes.
      <span
        ref={measureLabel}
        className={cn("inline-grid whitespace-nowrap", sizeClasses.text)}
      >
        <span
          className="col-start-1 row-start-1 invisible [text-box:trim-both_cap_alphabetic]"
          style={{ fontVariationSettings: fontWeights.semibold }}
          aria-hidden="true"
        >
          {label}
        </span>
        <span
          className={cn(
            "col-start-1 row-start-1 transition-[color,font-variation-settings] duration-80 [text-box:trim-both_cap_alphabetic]",
            isActive ? "text-foreground" : "text-muted-foreground"
          )}
          style={{
            fontVariationSettings: isSelected
              ? fontWeights.semibold
              : fontWeights.normal,
          }}
        >
          {label}
        </span>
      </span>
    );

    return (
      // Base UI Tab renders a native <button type="button"> and wires
      // role="tab", aria-selected, roving tabindex, and activation for us.
      // id/aria-controls are only overridden when an idPrefix is supplied so
      // externally rendered TabsSubtlePanel elements stay linked.
      <Tabs.Tab
        ref={(node: HTMLElement | null) => {
          const button = node as HTMLButtonElement | null;
          internalRef.current = button;
          if (typeof ref === "function") ref(button);
          else if (ref) (ref as React.MutableRefObject<HTMLButtonElement | null>).current = button;
        }}
        value={index}
        data-fluid-hover-index={index}
        id={idPrefix ? `${idPrefix}-tab-${index}` : undefined}
        aria-controls={idPrefix ? `${idPrefix}-panel-${index}` : undefined}
        aria-label={collapseLabel && !showLabel ? label : undefined}
        className={cn(
          // Fixed heights (was py-2 around a 19.5px line box ≈ 35.5px) so the
          // text-box trim on the label doesn't shrink the tab. Standalone
          // pills sit directly on the ladder's control height.
          "relative z-10 flex items-center cursor-pointer bg-transparent border-none outline-none",
          line
            ? // Local to IdeaRadar (line): the row's full height, and the
              // hover box's 10px each side of the label.
              "group/tab h-full gap-1.5 px-2.5"
            : [sizeClasses.control, sizeClasses.px, !collapseLabel && sizeClasses.gap, shape.bg],
          className
        )}
        {...props}
      >
        {/* Local to IdeaRadar (line): the selected tab's 2px line, as wide as
            its label and count, on the list's bottom edge, which its row lays
            over its own border. */}
        {line && isSelected && (
          <span
            ref={lineRef}
            aria-hidden
            data-slot="tab-line"
            className="pointer-events-none absolute inset-x-2.5 bottom-0 h-0.5 origin-left bg-foreground"
          />
        )}
        {/* Local to IdeaRadar (line): keyboard focus rings the hover box, not
            the whole 48px-tall tab. */}
        {line && (
          <span
            aria-hidden
            className="pointer-events-none absolute inset-x-0 top-1/2 h-8 -translate-y-1/2 rounded-lg border border-[color:var(--focus-ring,#6B97FF)] opacity-0 group-focus-visible/tab:opacity-100"
          />
        )}
        {Icon && (
          <Icon
            size={sizeClasses.icon}
            // Local to IdeaRadar, re-apply after any `shadcn add --overwrite`:
            // the stroke stays at 1.75 on hover and selection; only the
            // color answers.
            strokeWidth={1.75}
            className={cn(
              "shrink-0 transition-colors duration-80",
              isActive ? "text-foreground" : "text-muted-foreground"
            )}
          />
        )}
        {collapseLabel ? (
          <AnimatePresence initial={false}>
            {showLabel && (
              <motion.span
                key="label"
                className="overflow-hidden"
                // Until the measurement lands, let CSS resolve the width
                // instead of handing framer "auto": framer resolves an "auto"
                // target from the element's *visual* size, so under a scaled
                // ancestor (the /demo card, ~1.76x) it writes back a layout
                // width that much too wide, then springs back down when the
                // measured value arrives — the selected tab visibly pulses on
                // arrival. Plain CSS auto is the true layout width, and the
                // measured number that follows matches it exactly.
                style={labelWidth == null ? { width: "auto" } : undefined}
                initial={{ width: 0, opacity: 0, marginLeft: 0 }}
                animate={{
                  ...(labelWidth != null ? { width: labelWidth } : null),
                  opacity: 1,
                  // Matches the ladder's icon-to-label gap (gap-2 / gap-1.5).
                  marginLeft: sizeClasses.variant === "compact" ? 6 : 8,
                }}
                exit={{ width: 0, opacity: 0, marginLeft: 0 }}
                transition={{
                  ...spring.fast,
                  opacity: { duration: 0.06 },
                }}
              >
                {labelContent}
              </motion.span>
            )}
          </AnimatePresence>
        ) : (
          labelContent
        )}
        {trailing}
      </Tabs.Tab>
    );
  }
);

TabsSubtleItem.displayName = "TabsSubtleItem";

interface TabsSubtlePanelProps extends HTMLAttributes<HTMLDivElement> {
  index: number;
  selectedIndex: number;
  idPrefix: string;
  children: ReactNode;
}

// Rendered outside <TabsSubtle> at every call site, so it cannot use Base UI's
// Tabs.Panel (which requires the Tabs.Root context). It stays a plain tabpanel
// linked to its tab through the shared idPrefix.
const TabsSubtlePanel = forwardRef<HTMLDivElement, TabsSubtlePanelProps>(
  ({ index, selectedIndex, idPrefix, children, className, ...props }, ref) => {
    const isSelected = selectedIndex === index;

    return (
      <div
        ref={ref}
        id={`${idPrefix}-panel-${index}`}
        role="tabpanel"
        aria-labelledby={`${idPrefix}-tab-${index}`}
        hidden={!isSelected}
        tabIndex={-1}
        className={cn("outline-none", className)}
        {...props}
      >
        {isSelected && children}
      </div>
    );
  }
);

TabsSubtlePanel.displayName = "TabsSubtlePanel";

export { TabsSubtle, TabsSubtleItem, TabsSubtlePanel };
export default TabsSubtle;
