import type { Metadata } from "next";
import { AdminApp } from "@/components/admin/AdminApp";

export const metadata: Metadata = { title: "Console", robots: { index: false, follow: false }, referrer: "no-referrer" };
export default function Page() { return <AdminApp />; }
