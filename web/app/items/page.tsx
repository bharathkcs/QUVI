"use client";
import { Shell } from "@/components/Shell";
import { FeatureGate } from "@/components/feature-off";
import { ItemsView } from "@/components/views/items";
export default function Page() { return <Shell requireProject={true}><FeatureGate flag="items"><ItemsView /></FeatureGate></Shell>; }
