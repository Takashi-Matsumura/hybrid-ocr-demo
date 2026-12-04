import { GtDatasets } from "./gt-datasets";

export default function GtIndexPage() {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold">正解の作成</h1>
      <GtDatasets />
    </div>
  );
}
