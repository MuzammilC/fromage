"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

const EVERY_MS = 5_000;

/** Re-reads the page's data on a timer, so "grading in progress" turns into the Report. */
export function AutoRefresh() {
  const router = useRouter();
  useEffect(() => {
    const id = setInterval(() => router.refresh(), EVERY_MS);
    return () => clearInterval(id);
  }, [router]);
  return null;
}
