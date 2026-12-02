import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Ask the FastAPI docs",
  description: "Answers to FastAPI questions from the official documentation, with a citation for every claim.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
