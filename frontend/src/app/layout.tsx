import type { Metadata } from "next";
import { Big_Shoulders, Familjen_Grotesk } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import Header from "@/components/Header";
import Footer from "@/components/Footer";
import ChatWidget from "@/components/ChatWidget";

const display = Big_Shoulders({ subsets: ["latin"], weight: ["700", "800", "900"], variable: "--font-big-shoulders" });
const sans = Familjen_Grotesk({ subsets: ["latin"], variable: "--font-familjen" });

export const metadata: Metadata = {
  title: "Bortaresan – fanresor till Hammarbys bortamatcher",
  description: "Flyg, hotell och matchbiljett i ett paket till Hammarbys bortamatcher. Demo.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="sv" className={`${display.variable} ${sans.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col font-sans">
        <AuthProvider>
          <a href="#innehall" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-scarf focus:p-2">Hoppa till innehåll</a>
          <Header />
          <main id="innehall" className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6">{children}</main>
          <Footer />
          <ChatWidget />
        </AuthProvider>
      </body>
    </html>
  );
}
