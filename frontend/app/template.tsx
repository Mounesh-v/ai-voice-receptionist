import type { ReactNode } from "react";
import { PageReveal } from "@/components/ui/MotionPrimitives";

export default function Template({ children }: { children: ReactNode }) {
  return <PageReveal>{children}</PageReveal>;
}
