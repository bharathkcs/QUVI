"use client";
import { Suspense } from "react";
import { PortalView } from "@/components/views/portal";
import { useQuery } from "@/lib/app";
function Inner() { const q = useQuery("t");
  // /b/{token} serves this page directly, so the token stays in the path and never reaches a query string.
  const tk = q || (typeof window !== "undefined" && window.location.pathname.startsWith("/b/") ? window.location.pathname.split("/").filter(Boolean).pop() || null : null);
    return tk ? <PortalView token={tk} /> : <p className="muted">Loading…</p>; }
export default function Page() {
  return (
    <>
      <header className="top u-static"><div className="brand u-bare"><span className="logo" aria-hidden="true">P</span><span className="name">Vendor bid portal</span></div></header>
      <main id="main" className="page u-maxw-860"><Suspense><Inner /></Suspense></main>
    </>);
}
