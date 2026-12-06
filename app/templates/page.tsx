import { TemplatesIndex } from "./templates-index";

export default function TemplatesPage() {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold">帳票テンプレート</h1>
      <p className="text-sm text-[var(--text-secondary)]">
        帳票の見本を開いて、読み取りたい数値の欄をマウスで囲みます。囲んだ欄は VLM がその場で読み取るので、テンプレートとして使えるかを確かめられます。
      </p>
      <TemplatesIndex />
    </div>
  );
}
