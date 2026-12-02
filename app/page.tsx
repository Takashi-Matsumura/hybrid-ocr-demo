import { ExperimentForm } from "./experiment-form";
import { RunList } from "./run-list";

export default function Home() {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">実験の設定と実行</h1>
      <ExperimentForm />
      <RunList />
    </div>
  );
}
