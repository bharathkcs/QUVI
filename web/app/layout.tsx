import type { Metadata, Viewport } from "next";
import "./tokens.css";
import "./base.css";
import "./shared.css";
import "./visual.css";
import "./highlights.css";
import "./premium.css";
import "./area-packages.css";
import "./area-items.css";
import "./area-alerts.css";
import "./area-governance.css";
import "./area-assistant.css";
import "./utilities.css";
import "./login.css";
import "./answer.css";
import "./landing.css";
import "./landing-visual.css";
import "./landing-story.css";
import "./landing-show.css";
import "./admin.css";
import "./admin-dash.css";
import "./mono.css";
import "./home.css";
import "./frame.css";
import "./packages.css";
import "./package-tabs.css";
import "./equipment.css";
import "./assistant-chat.css";
import "./redesign.css";
import "./console-ai.css";
import "./items-redesign.css";
import { AppProvider } from "@/lib/app";
import { AssistantProvider } from "@/components/assistant";
import { BOOT_SCRIPT } from "@/lib/prefs";

export const metadata: Metadata = { title: "QUVI · AI-powered procurement & supply-chain intelligence", description: "QUVI (Quality · Unified · Vendor · Intelligence): bid leveling, vendor checks and delivery risk for project procurement.",
  icons: { icon: "/brand/quvi-icon-64.png", apple: "/brand/quvi-icon-192.png" } };
export const viewport: Viewport = { themeColor: "#f5f6fa" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: BOOT_SCRIPT }} /></head>
      <body><AppProvider><AssistantProvider>{children}</AssistantProvider></AppProvider></body>
    </html>
  );
}
