"use client";
import { Suspense } from "react";
import { ClipLibrary } from "@/components/clip-library";
import { Loading, PageHeader } from "@/components/ui";

export default function Page() {
  return (
    <div>
      <PageHeader title="Clip library" subtitle="Every clip from every campaign. Select several to approve, edit or export in bulk." />
      <Suspense fallback={<Loading />}><ClipLibrary /></Suspense>
    </div>
  );
}
