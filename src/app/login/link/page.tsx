import type { Metadata } from "next";
import { Suspense } from "react";
import { LinkSignIn } from "./LinkSignIn";

export const metadata: Metadata = { title: "Signing in", robots: { index: false } };

export default function LinkPage() {
  return (
    <Suspense>
      <LinkSignIn />
    </Suspense>
  );
}
