"use client";
import { Shell } from "@/components/Shell";
import { FeatureGate } from "@/components/feature-off";
import { IntakeInboxView } from "@/components/views/intake-inbox";
export default function Page() { return <Shell requireProject={true}><FeatureGate flag="packages"><IntakeInboxView /></FeatureGate></Shell>; }
