import type { Metadata } from "next";
import { Suspense } from "react";
import { VerifyView } from "./VerifyView";

export const metadata: Metadata = { title: "Confirm your email", robots: { index: false } };

export default function VerifyPage() {
  return (
    <Suspense>
      <VerifyView />
    </Suspense>
  );
}
