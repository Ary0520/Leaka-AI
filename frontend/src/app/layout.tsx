import type { Metadata } from "next";
import "./globals.css";
import { ReactQueryProvider } from "./providers";
import { ConditionalShell } from "@/components/conditional-shell";
import { Toaster } from "@/components/ui/toaster";

export const metadata: Metadata = {
  metadataBase: new URL("https://www.leaka.live"),
  alternates: {
    canonical: "/",
  },
  title: {
    default: "Leaka: free, open-source AI testing for web apps",
    template: "%s | Leaka AI"
  },
  description: "Leaka AI is an open-source, self-hosted AI QA agent. Describe a test in plain English; an agent runs it against your web app and reports back with screenshots to Slack, Jira or Linear.",
  keywords: ["AI testing", "open-source QA", "self-hosted testing", "end-to-end testing", "test automation", "Leaka"],
  authors: [{ name: "Leaka AI" }],
  creator: "Leaka AI",
  icons: {
    icon: "/favicon.png",
    apple: "/favicon.png",
  },
  openGraph: {
    type: "website",
    locale: "en_US",
    url: "https://www.leaka.live",
    title: "Leaka: free, open-source AI testing for web apps",
    description: "Leaka AI is an open-source, self-hosted AI QA agent. Describe a test in plain English; an agent runs it against your web app and reports back with screenshots to Slack, Jira or Linear.",
    siteName: "Leaka AI",
    images: [
      {
        url: "https://www.leaka.live/share.png",
        width: 1200,
        height: 630,
        alt: "Leaka, an AI tester you can run yourself",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "Leaka: free, open-source AI testing for web apps",
    description: "Leaka AI is an open-source, self-hosted AI QA agent. Describe a test in plain English; an agent runs it against your web app and reports back with screenshots to Slack, Jira or Linear.",
    images: ["https://www.leaka.live/share.png"],
  },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: true,
      follow: true,
      'max-video-preview': -1,
      'max-image-preview': 'large',
      'max-snippet': -1,
    },
  },
};

import { JetBrains_Mono, Instrument_Sans, Instrument_Serif } from "next/font/google";

const jetbrainsMono = JetBrains_Mono({ subsets: ["latin"], variable: "--font-jetbrains" });
const instrumentSans = Instrument_Sans({ subsets: ["latin"], variable: "--font-instrument" });
const instrumentSerif = Instrument_Serif({ subsets: ["latin"], weight: "400", variable: "--font-instrument-serif" });

import NextTopLoader from 'nextjs-toploader';

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className={`min-h-screen bg-background ${instrumentSans.variable} ${instrumentSerif.variable} ${jetbrainsMono.variable} font-sans antialiased`}>
        <NextTopLoader color="#5E6AD2" showSpinner={false} />
        <ReactQueryProvider>
          <ConditionalShell>{children}</ConditionalShell>
          <Toaster />
        </ReactQueryProvider>
      </body>
    </html>
  );
}
