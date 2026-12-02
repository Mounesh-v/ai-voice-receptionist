"use client";

import gsap from "gsap";
import { useGSAP } from "@gsap/react";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import type { PointerEvent } from "react";

if (typeof window !== "undefined") {
  gsap.registerPlugin(useGSAP, ScrollTrigger);
}

export { gsap, useGSAP, ScrollTrigger };

/**
 * Run a GSAP setup callback only when the user has not requested reduced motion.
 * Falls back to immediate final state via `gsap.matchMedia()`.
 */
export function runWithReducedMotion(
  animate: () => void,
  reduced?: () => void,
) {
  const mm = gsap.matchMedia();
  mm.add("(prefers-reduced-motion: no-preference)", () => {
    animate();
  });
  if (reduced) {
    mm.add("(prefers-reduced-motion: reduce)", () => {
      reduced();
    });
  }
  return mm;
}

/**
 * Tactile press micro-interaction handlers (`scale: 0.98` on press) for primary CTAs.
 */
export function pressDown(event: PointerEvent<HTMLElement>) {
  if (
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  ) {
    return;
  }
  gsap.to(event.currentTarget, {
    scale: 0.98,
    duration: 0.12,
    ease: "power2.out",
    overwrite: "auto",
  });
}

export function pressRelease(event: PointerEvent<HTMLElement>) {
  gsap.to(event.currentTarget, {
    scale: 1,
    duration: 0.18,
    ease: "power2.out",
    clearProps: "transform",
    overwrite: "auto",
  });
}

export const tactilePressProps = {
  onPointerDown: pressDown,
  onPointerUp: pressRelease,
  onPointerLeave: pressRelease,
  onPointerCancel: pressRelease,
};
