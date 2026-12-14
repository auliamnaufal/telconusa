import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";
import NgrokFetch from "@/components/NgrokFetch";

// Font latin disimpan di repo (font variabel, satu berkas per keluarga) supaya build tidak
// memanggil fonts.googleapis.com; dulu build gagal saat unduhan font tersendat.
const jakarta = localFont({ src: "./fonts/jakarta.woff2", weight: "600 800", style: "normal", variable: "--font-jakarta", display: "swap" });
const inter = localFont({ src: "./fonts/inter.woff2", weight: "400 700", style: "normal", variable: "--font-inter", display: "swap" });
const mono = localFont({ src: "./fonts/jetbrains-mono.woff2", weight: "400 600", style: "normal", variable: "--font-mono", display: "swap" });

export const metadata: Metadata = {
  title: "TelcoNusa CRM Internal Portal — PT TelkoNusa Digital",
  description: "Portal Internal Divisi CRM & Teknisi Lapangan PT TelkoNusa Digital (Autentikasi Terpusat HRM).",
  icons: { icon: "/brand/logos/telconusa-orbit-icon.svg" },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="id" className={`${jakarta.variable} ${inter.variable} ${mono.variable}`}>
      <body className="antialiased">
        <NgrokFetch />
        {children}
      </body>
    </html>
  );
}
