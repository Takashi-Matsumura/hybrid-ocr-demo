import { Suspense } from "react";
import { PageDetail } from "./page-detail";

async function Inner({ params }: { params: Promise<{ id: string; pageId: string }> }) {
  const { id, pageId } = await params;
  return <PageDetail runId={Number(id)} pageId={Number(pageId)} />;
}

export default function RunPagePage({ params }: PageProps<"/runs/[id]/pages/[pageId]">) {
  return (
    <Suspense fallback={<p className="text-sm">読み込み中…</p>}>
      <Inner params={params} />
    </Suspense>
  );
}
