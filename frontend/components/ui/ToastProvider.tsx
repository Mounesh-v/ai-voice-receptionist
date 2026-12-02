"use client";

import { Toaster } from "sonner";
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  Loader2,
  XCircle,
} from "lucide-react";

export function ToastProvider() {
  return (
    <Toaster
      position="bottom-right"
      duration={3500}
      closeButton
      visibleToasts={4}
      className="z-50"
      icons={{
        success: (
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-[#E6F2EE] text-[#2A7B67]">
            <CheckCircle2 aria-hidden="true" size={15} strokeWidth={2} />
          </span>
        ),
        info: (
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-[#FDF1E8] text-[#D97736]">
            <Info aria-hidden="true" size={15} strokeWidth={2} />
          </span>
        ),
        warning: (
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-[#FDF1E8] text-[#D97736]">
            <AlertTriangle aria-hidden="true" size={15} strokeWidth={2} />
          </span>
        ),
        error: (
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-[#FDF0EE] text-[#C2594A]">
            <XCircle aria-hidden="true" size={15} strokeWidth={2} />
          </span>
        ),
        loading: (
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-[#E6F2EE] text-[#2A7B67]">
            <Loader2 aria-hidden="true" className="animate-spin" size={15} strokeWidth={2} />
          </span>
        ),
      }}
      toastOptions={{
        classNames: {
          toast:
            "group flex w-full items-center gap-3 rounded-xl border border-[#E2E7E1] bg-[#FFFFFF] px-4 py-3 font-body text-sm text-[#162420] shadow-lg",
          title: "font-medium text-[#162420] leading-snug",
          description: "text-xs text-[#5D6E68] mt-0.5",
          success: "border-l-4 border-l-[#2A7B67]",
          info: "border-l-4 border-l-[#D97736]",
          warning: "border-l-4 border-l-[#D97736]",
          error: "border-l-4 border-l-[#C2594A]",
          closeButton:
            "cursor-pointer border border-[#E2E7E1] bg-[#FFFFFF] text-[#5D6E68] hover:bg-[#EEF1EC] hover:text-[#162420]",
          actionButton:
            "cursor-pointer rounded-md bg-[#2A7B67] px-2.5 py-1 text-xs font-medium text-white hover:bg-[#216353]",
          cancelButton:
            "cursor-pointer rounded-md bg-[#EEF1EC] px-2.5 py-1 text-xs font-medium text-[#162420] hover:bg-[#E2E7E1]",
        },
      }}
    />
  );
}
