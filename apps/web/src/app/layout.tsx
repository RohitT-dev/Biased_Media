import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { BottomNav } from "@/components/BottomNav";
import { Header } from "@/components/Header";
import { ServiceWorkerRegister } from "@/components/ServiceWorkerRegister";
import { getT } from "@/lib/lang";

import "./globals.css";
import { Providers } from "./providers";

export const metadata: Metadata = {
  title: { default: "Nazariya — Same news. Different nazariya.", template: "%s · Nazariya" },
  description:
    "See how news about your constituency is covered, fact-check claims, and compare your area's record — Uttar Pradesh first.",
  applicationName: "Nazariya",
  manifest: "/manifest.webmanifest",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#fbfaf7" },
    { media: "(prefers-color-scheme: dark)", color: "#121212" },
  ],
  width: "device-width",
  initialScale: 1,
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const { lang, t } = await getT();
  return (
    <html lang={lang === "hi" ? "hi" : "en-IN"}>
      <body className="min-h-dvh pb-16 md:pb-0">
        <Providers>
          <Header lang={lang} tagline={t("app.tagline")} name={t("app.name")} />
          <main className="mx-auto max-w-6xl px-4 py-4">{children}</main>
          <BottomNav lang={lang} />
          <ServiceWorkerRegister />
        </Providers>
      </body>
    </html>
  );
}
