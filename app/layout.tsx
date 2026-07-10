import type { Metadata } from "next";
import { Manrope } from "next/font/google";
import "./globals.css";
import "./modules.css";

const manrope = Manrope({ variable: "--font-app", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "LabCore ERP | VY Research Centre",
  description: "Private laboratory ERP, LIMS, GST billing and inventory workspace.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className={manrope.variable}>
        {children}
      </body>
    </html>
  );
}
