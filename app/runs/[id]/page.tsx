import { Suspense } from "react";
import { RunDetail } from "./run-detail";

async function Inner({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <RunDetail runId={Number(id)} />;
}

export default function RunPage({ params }: PageProps<"/runs/[id]">) {
  return (
    <Suspense fallback={<p className="text-sm">読み込み中…</p>}>
      <Inner params={params} />
    </Suspense>
  );
}
