import React from "react";
import "./globals.css";

export const metadata = {
  title: "All-in-One Agentic AI Platform",
  description: "Autonomous AI Chat, Image Studio, Video Production & Super Admin Suite",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ar" dir="rtl">
      <body className="bg-zinc-950 text-zinc-100 antialiased">{children}</body>
    </html>
  );
}
