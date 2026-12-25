import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { Providers } from "@/components/shell/providers";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "startIN", template: "%s | startIN" },
  description: "Give an objective to a team of specialised agents and follow the work.",
  icons: { icon: "/icon.svg" },
};

export const viewport: Viewport = { themeColor: "#080807", colorScheme: "dark" };

// Every page is rendered per request: the Content-Security-Policy carries a new nonce each time.
export const dynamic = "force-dynamic";

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
