import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Hybrid OCR Bench",
  description: "AI-OCR × VLM ハイブリッド文字起こしの検証",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="ja" className="h-full antialiased">
      <body className="min-h-full flex flex-col">
        <header className="border-b border-[var(--hairline)] bg-[var(--surface-1)]">
          <nav className="mx-auto flex max-w-7xl items-center gap-6 px-6 py-3 text-sm">
            <span className="font-semibold">Hybrid OCR Bench</span>
            <Link href="/" className="text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
              実験の設定と実行
            </Link>
            <Link href="/results" className="text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
              結果の一覧
            </Link>
            <Link href="/gt" className="text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
              正解の作成
            </Link>
            <Link href="/templates" className="text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
              帳票テンプレート
            </Link>
          </nav>
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-6">{children}</main>
      </body>
    </html>
  );
}
