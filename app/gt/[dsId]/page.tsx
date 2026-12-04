import { Suspense } from "react";
import { GtPages } from "./gt-pages";

async function Inner({ params }: { params: Promise<{ dsId: string }> }) {
  const { dsId } = await params;
  return <GtPages dsId={Number(dsId)} />;
}

export default function GtDatasetPage({ params }: PageProps<"/gt/[dsId]">) {
  return (
    <Suspense fallback={<p className="text-sm">読み込み中…</p>}>
      <Inner params={params} />
    </Suspense>
  );
}
