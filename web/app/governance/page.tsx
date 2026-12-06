"use client";
import { Suspense } from "react";
import { Shell } from "@/components/Shell";
import { GovernanceView } from "@/components/views/governance";
import { useQuery } from "@/lib/app";
function Inner() { const tab = useQuery("tab") || "overview"; return <GovernanceView key={tab} initialTab={tab} />; }
export default function Page() { return <Shell requireProject={true}><Suspense><Inner /></Suspense></Shell>; }
