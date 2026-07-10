import type { Metadata } from "next";
import { LabCoreApp } from "./labcore-app";

export const metadata: Metadata = {
  title: "LabCore ERP | Laboratory Operations",
  description: "Private ERP, billing and laboratory management workspace.",
};

export default function Home() {
  return <LabCoreApp />;
}
