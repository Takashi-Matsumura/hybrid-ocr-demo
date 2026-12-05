import { Suspense } from "react";
import { NumbersEditor } from "./numbers-editor";

async function Inner({ params }: { params: Promise<{ dsId: string; pageId: string }> }) {
  const { dsId, pageId } = await params;
  return <NumbersEditor dsId={Number(dsId)} pageId={Number(pageId)} />;
}

export default function NumbersPage({ params }: PageProps<"/gt/[dsId]/[pageId]/numbers">) {
  return (
    <Suspense fallback={<p className="text-sm">読み込み中…</p>}>
      <Inner params={params} />
    </Suspense>
  );
}
