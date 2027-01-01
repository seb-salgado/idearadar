"use client";

import { forwardRef, type ReactNode } from "react";
import { motion } from "motion/react";
import { cn } from "@/lib/utils";
import { spring } from "@/lib/springs";
import { usePopupShape } from "@/lib/shape-context";
import { Elevated } from "@/lib/elevated";
import { popupMotionClass } from "@/lib/popup";

/**
 * The popup surface both flavors render inside their positioner: the spring
 * scale-in, the elevated card, and the exit that holds the unmount until it
 * finishes. `onExitComplete` releases the flavor's deferred unmount.
 */
export const DatePickerPopupFrame = forwardRef<
  HTMLDivElement,
  {
    open: boolean;
    onExitComplete: () => void;
    className?: string;
    children: ReactNode;
  }
>(({ open, onExitComplete, className, children }, ref) => {
  const shape = usePopupShape();
  return (
  <motion.div
    className={cn("outline-none", popupMotionClass)}
    initial={{ opacity: 0, y: "var(--popup-enter-y)", scaleY: 0.96 }}
    animate={
      open
        ? { opacity: 1, y: 0, scaleY: 1 }
        : { opacity: 0, y: "var(--popup-enter-y)", scaleY: 0.96 }
    }
    transition={open ? spring.fast : spring.fast.exit}
    onAnimationComplete={() => {
      if (!open) onExitComplete();
    }}
  >
    <Elevated
      ref={ref}
      offset={2}
      shadowLevel={3}
      data-slot="date-picker-popup"
      className={cn(shape.container, "outline-none select-none", className)}
    >
      {children}
    </Elevated>
  </motion.div>
  );
});
DatePickerPopupFrame.displayName = "DatePickerPopupFrame";
