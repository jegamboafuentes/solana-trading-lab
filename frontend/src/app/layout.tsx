import type { Metadata } from "next";
import "./globals.css";

const description = "Experimental spot desk for Solana-ecosystem markets. Created by Metaverse Professional.";
const siteUrl = "https://solana-trading-lab.metaverseprofessional.tech";

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl),
  title: "Solana Trading Lab",
  description,
  applicationName: "Solana Trading Lab",
  authors: [{ name: "Enrique Gamboa", url: "https://enriquegamboa.info/" }],
  creator: "Metaverse Professional",
  manifest: "/manifest.webmanifest",
  icons: {
    icon: [
      { url: "/favicon.ico" },
      { url: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { url: "/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
    apple: [{ url: "/apple-touch-icon.png", sizes: "180x180", type: "image/png" }],
  },
  appleWebApp: {
    capable: true,
    title: "Solana Lab",
    statusBarStyle: "black-translucent",
  },
  other: {
    "apple-mobile-web-app-capable": "yes",
  },
  openGraph: {
    type: "website",
    url: siteUrl,
    siteName: "Solana Trading Lab",
    title: "Solana Trading Lab",
    description,
    images: [{ url: "/og.png", width: 1200, height: 630, alt: "Solana Trading Lab" }],
  },
  twitter: {
    card: "summary_large_image",
    title: "Solana Trading Lab",
    description,
    images: ["/og.png"],
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="font-sans antialiased">{children}</body>
    </html>
  );
}
