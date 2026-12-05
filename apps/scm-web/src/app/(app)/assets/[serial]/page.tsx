"use client";

import { useParams } from "next/navigation";
import { AssetDetail } from "@/features/assets/AssetDetail";

export default function Page() {
  const params = useParams<{ serial: string }>();
  return <AssetDetail serialNumber={decodeURIComponent(params.serial)} />;
}
