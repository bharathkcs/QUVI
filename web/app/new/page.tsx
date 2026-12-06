"use client";
import { Shell } from "@/components/Shell";
import { NewProjectView } from "@/components/views/newproject";
export default function Page() { return <Shell requireProject={false}><NewProjectView /></Shell>; }
