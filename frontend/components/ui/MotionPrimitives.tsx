"use client";

import { useRef, type ReactNode, type RefObject } from "react";
import { gsap, useGSAP } from "@/lib/gsap";

type PageRevealProps = {
  children: ReactNode;
  className?: string;
  staggerSelector?: string;
};

export function PageReveal({
  children,
  className = "",
  staggerSelector = '[data-motion="card"]',
}: PageRevealProps) {
  const containerRef = useRef<HTMLDivElement>(null);

  useGSAP(
    () => {
      const root = containerRef.current;
      if (!root) return;

      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.fromTo(
          root,
          { opacity: 0, y: 12 },
          {
            opacity: 1,
            y: 0,
            duration: 0.4,
            ease: "power3.out",
            clearProps: "transform",
          },
        );

        const cards = root.querySelectorAll(staggerSelector);
        if (cards.length > 0) {
          gsap.fromTo(
            cards,
            { opacity: 0, y: 14 },
            {
              opacity: 1,
              y: 0,
              duration: 0.42,
              stagger: 0.06,
              ease: "power3.out",
              clearProps: "transform",
            },
          );
        }
      });

      return () => mm.revert();
    },
    { scope: containerRef },
  );

  return (
    <div ref={containerRef} className={className}>
      {children}
    </div>
  );
}

/**
 * Staggers table rows smoothly (`opacity: 0, y: 6`, `stagger: 0.03`) once data renders.
 */
export function useTableRowStagger(
  tableRef: RefObject<HTMLElement | null>,
  rowCount: number,
  loading = false,
) {
  useGSAP(
    () => {
      if (loading || rowCount <= 0) return;
      const root = tableRef.current;
      if (!root) return;

      const rows = root.querySelectorAll("tbody tr");
      if (!rows.length) return;

      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.fromTo(
          rows,
          { opacity: 0, y: 6 },
          {
            opacity: 1,
            y: 0,
            duration: 0.35,
            stagger: 0.03,
            ease: "power3.out",
            clearProps: "transform",
          },
        );
      });

      return () => mm.revert();
    },
    { scope: tableRef, dependencies: [rowCount, loading] },
  );
}
