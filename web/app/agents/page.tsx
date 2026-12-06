"use client";
import { Shell } from "@/components/Shell";
import { GovernanceView } from "@/components/views/governance";
export default function Page() { return <Shell requireProject={true}><GovernanceView initialTab="assistants" /></Shell>; }
