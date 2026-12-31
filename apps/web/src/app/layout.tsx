import type { Metadata } from "next";
import {
  Crimson_Pro,
  Noto_Sans_Devanagari,
  Noto_Serif_Devanagari,
  PT_Sans,
  Spline_Sans_Mono,
} from "next/font/google";
import type { ReactNode } from "react";

import { AppShell } from "@/components/app-shell";

import "./globals.css";

const crimsonPro = Crimson_Pro({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-crimson-pro",
  display: "swap",
});

const notoSerifDevanagari = Noto_Serif_Devanagari({
  subsets: ["devanagari"],
  weight: ["400", "600", "700"],
  variable: "--font-noto-serif-devanagari",
  display: "swap",
});

const ptSans = PT_Sans({
  subsets: ["latin"],
  weight: ["400", "700"],
  variable: "--font-pt-sans",
  display: "swap",
});

const notoSansDevanagari = Noto_Sans_Devanagari({
  subsets: ["devanagari"],
  weight: ["400", "600", "700"],
  variable: "--font-noto-sans-devanagari",
  display: "swap",
});

const splineSansMono = Spline_Sans_Mono({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-spline-sans-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "GuruVaani — Spiritual Discourse Archive & Q&A",
  description:
    "Explore Hindi and Marathi spiritual discourses with exact audio timestamps, transparent transcription and indexing pipelines, and citation-backed answers.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: ReactNode;
}>) {
  const fontVariables = [
    crimsonPro.variable,
    notoSerifDevanagari.variable,
    ptSans.variable,
    notoSansDevanagari.variable,
    splineSansMono.variable,
  ].join(" ");

  return (
    <html lang="en" className={fontVariables}>
      <body className="font-sans">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
