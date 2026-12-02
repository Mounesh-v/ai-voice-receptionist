"use client";

import { useRef, useState } from "react";
import { gsap, useGSAP } from "@/lib/gsap";

type AnimatedCounterProps = {
  value: number | string;
  suffix?: string;
  prefix?: string;
  decimals?: number;
  className?: string;
  duration?: number;
};

function parseCounterValue(
  raw: number | string,
  explicitSuffix: string,
  explicitDecimals?: number,
): {
  numeric: number | null;
  decimals: number;
  suffix: string;
  useLocale: boolean;
} {
  if (typeof raw === "number" && Number.isFinite(raw)) {
    const inferredDecimals =
      explicitDecimals ?? (Number.isInteger(raw) ? 0 : 1);
    return {
      numeric: raw,
      decimals: inferredDecimals,
      suffix: explicitSuffix,
      useLocale: Number.isInteger(raw) && raw >= 1000,
    };
  }

  const str = String(raw).trim();
  const match = str.match(/^(-?[\d,]+(?:\.\d+)?)\s*(%?)$/);
  if (!match) {
    return { numeric: null, decimals: 0, suffix: "", useLocale: false };
  }

  const numPart = match[1].replace(/,/g, "");
  const parsed = Number(numPart);
  if (!Number.isFinite(parsed)) {
    return { numeric: null, decimals: 0, suffix: "", useLocale: false };
  }

  const dotIdx = numPart.indexOf(".");
  const inferredDecimals =
    explicitDecimals ?? (dotIdx >= 0 ? numPart.length - dotIdx - 1 : 0);

  return {
    numeric: parsed,
    decimals: inferredDecimals,
    suffix: explicitSuffix || match[2] || "",
    useLocale: match[1].includes(",") || (inferredDecimals === 0 && parsed >= 1000),
  };
}

export function AnimatedCounter({
  value,
  suffix = "",
  prefix = "",
  decimals,
  className = "",
  duration = 0.9,
}: AnimatedCounterProps) {
  const spanRef = useRef<HTMLSpanElement>(null);
  const parsed = parseCounterValue(value, suffix, decimals);
  const [display, setDisplay] = useState<string>(() => {
    if (parsed.numeric === null) return String(value);
    const formatted =
      parsed.decimals > 0
        ? parsed.numeric.toFixed(parsed.decimals)
        : parsed.useLocale
          ? Math.round(parsed.numeric).toLocaleString()
          : String(Math.round(parsed.numeric));
    return `${prefix}${formatted}${parsed.suffix}`;
  });

  useGSAP(
    () => {
      if (parsed.numeric === null) {
        setDisplay(String(value));
        return;
      }

      const target = parsed.numeric;
      const formatNum = (n: number) => {
        const body =
          parsed.decimals > 0
            ? n.toFixed(parsed.decimals)
            : parsed.useLocale
              ? Math.round(n).toLocaleString()
              : String(Math.round(n));
        return `${prefix}${body}${parsed.suffix}`;
      };

      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: reduce)", () => {
        setDisplay(formatNum(target));
      });
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        const obj = { val: 0 };
        gsap.to(obj, {
          val: target,
          duration,
          ease: "power2.out",
          onUpdate: () => setDisplay(formatNum(obj.val)),
          onComplete: () => setDisplay(formatNum(target)),
        });
      });

      return () => mm.revert();
    },
    { scope: spanRef, dependencies: [value, suffix, prefix, decimals, duration] },
  );

  return (
    <span ref={spanRef} className={`tabular-nums ${className}`}>
      {display}
    </span>
  );
}
