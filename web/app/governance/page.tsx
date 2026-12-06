"use client";
/** AI governance is no longer a user page (it lives in the admin console); old links land on Home. */
import { useRouter } from "next/navigation";
import { useEffect } from "react";
export default function Page() {
  const router = useRouter();
  useEffect(() => { router.replace("/"); }, [router]);
  return null;
}
