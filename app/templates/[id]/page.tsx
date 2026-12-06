import { Suspense } from "react";
import { TemplateEditor } from "./template-editor";

async function Inner({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <TemplateEditor id={Number(id)} />;
}

export default function TemplatePage({ params }: PageProps<"/templates/[id]">) {
  return (
    <Suspense fallback={<p className="text-sm">読み込み中…</p>}>
      <Inner params={params} />
    </Suspense>
  );
}
