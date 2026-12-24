import { useCallback, useEffect, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from "react";

export interface ResizeHandleProps {
  orientation: "vertical" | "horizontal";
  ariaLabel: string;
  value: number;
  min: number;
  max: number;
  inverted?: boolean;
  onChange: (next: number) => void;
  onReset: () => void;
  className?: string;
}

function clampValue(next: number, min: number, max: number): number {
  if (!Number.isFinite(next)) return min;
  return Math.round(Math.min(max, Math.max(min, next)));
}

function computeKeyboardDelta(
  key: string,
  orientation: "vertical" | "horizontal",
  step: number,
  inverted: boolean,
): number | null {
  let rawDelta: number | null = null;
  if (orientation === "vertical") {
    if (key === "ArrowLeft") rawDelta = -step;
    else if (key === "ArrowRight") rawDelta = step;
  } else {
    if (key === "ArrowUp") rawDelta = -step;
    else if (key === "ArrowDown") rawDelta = step;
  }
  if (rawDelta === null) return null;
  return inverted ? -rawDelta : rawDelta;
}

/** Accessible drag, keyboard, and double-click separator for workbench panes. */
export function ResizeHandle({
  orientation,
  ariaLabel,
  value,
  min,
  max,
  inverted = false,
  onChange,
  onReset,
  className,
}: ResizeHandleProps) {
  const [dragging, setDragging] = useState(false);
  const cleanupRef = useRef<(() => void) | null>(null);

  const stopDragging = useCallback(() => {
    cleanupRef.current?.();
    cleanupRef.current = null;
  }, []);

  useEffect(() => stopDragging, [stopDragging]);

  const handlePointerDown = useCallback(
    (e: ReactPointerEvent<HTMLDivElement>) => {
      if (e.button > 0) return;
      e.preventDefault();
      stopDragging();

      const target = e.currentTarget;
      const pointerId = e.pointerId;
      try {
        target.setPointerCapture?.(pointerId);
      } catch {
        // jsdom does not implement active pointer tracking for synthetic events.
      }

      const startPos = orientation === "vertical" ? e.clientX : e.clientY;
      const startValue = value;
      setDragging(true);
      document.body.classList.add("wb-resizing");

      const onMove = (ev: Event) => {
        const ptr = ev as PointerEvent;
        const current = orientation === "vertical" ? ptr.clientX : ptr.clientY;
        if (!Number.isFinite(current)) return;
        const rawDelta = current - startPos;
        const delta = inverted ? -rawDelta : rawDelta;
        onChange(clampValue(startValue + delta, min, max));
      };

      const finish = () => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", finish);
        window.removeEventListener("pointercancel", finish);
        document.body.classList.remove("wb-resizing");
        try {
          target.releasePointerCapture?.(pointerId);
        } catch {
          // Ignore synthetic release errors.
        }
        setDragging(false);
        cleanupRef.current = null;
      };

      cleanupRef.current = finish;
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", finish);
      window.addEventListener("pointercancel", finish);
    },
    [inverted, max, min, onChange, orientation, stopDragging, value],
  );

  const handleKeyDown = useCallback(
    (e: ReactKeyboardEvent<HTMLDivElement>) => {
      if (e.key === "Enter") {
        e.preventDefault();
        onReset();
        return;
      }
      if (e.key === "Home") {
        e.preventDefault();
        onChange(clampValue(min, min, max));
        return;
      }
      if (e.key === "End") {
        e.preventDefault();
        onChange(clampValue(max, min, max));
        return;
      }
      const step = e.shiftKey ? 48 : 16;
      const delta = computeKeyboardDelta(e.key, orientation, step, inverted);
      if (delta === null) return;
      e.preventDefault();
      onChange(clampValue(value + delta, min, max));
    },
    [inverted, max, min, onChange, onReset, orientation, value],
  );

  const classes = [
    "wb-resize-handle",
    orientation,
    dragging ? "active" : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div
      role="separator"
      aria-orientation={orientation}
      aria-label={ariaLabel}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
      tabIndex={0}
      className={classes}
      onPointerDown={handlePointerDown}
      onKeyDown={handleKeyDown}
      onDoubleClick={onReset}
    />
  );
}
