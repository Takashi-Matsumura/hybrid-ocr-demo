import { Suspense } from "react";
import { GtEditor } from "./gt-editor";

async function Inner({ params }: { params: Promise<{ dsId: string; pageId: string }> }) {
  const { dsId, pageId } = await params;
  return <GtEditor dsId={Number(dsId)} pageId={Number(pageId)} />;
}

export default function GtEditPage({ params }: PageProps<"/gt/[dsId]/[pageId]">) {
  return (
    <Suspense fallback={<p className="text-sm">読み込み中…</p>}>
      <Inner params={params} />
    </Suspense>
  );
}
