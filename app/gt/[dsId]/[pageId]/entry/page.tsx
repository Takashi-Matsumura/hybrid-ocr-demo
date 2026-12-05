import { Suspense } from "react";
import { EntryEditor } from "./entry-editor";

async function Inner({ params }: { params: Promise<{ dsId: string; pageId: string }> }) {
  const { dsId, pageId } = await params;
  return <EntryEditor dsId={Number(dsId)} pageId={Number(pageId)} />;
}

export default function EntryPage({ params }: PageProps<"/gt/[dsId]/[pageId]/entry">) {
  return (
    <Suspense fallback={<p className="text-sm">読み込み中…</p>}>
      <Inner params={params} />
    </Suspense>
  );
}
