import type { Metadata } from "next";
import Admin from "@/components/Admin";

export const metadata: Metadata = {
  title: "Admin: Ask the FastAPI docs",
  robots: { index: false },
};

export default function AdminPage() {
  return <Admin />;
}
