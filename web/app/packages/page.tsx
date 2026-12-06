"use client";
import { Shell } from "@/components/Shell";
import { FeatureGate } from "@/components/feature-off";
import { PackagesView } from "@/components/views/packages";
export default function Page() { return <Shell requireProject={true}><FeatureGate flag="packages"><PackagesView /></FeatureGate></Shell>; }
