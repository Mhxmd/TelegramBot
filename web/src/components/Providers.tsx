"use client";

import { TonConnectUIProvider } from "@tonconnect/ui-react";
import React, { useEffect, useState } from "react";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ||
  (typeof window !== "undefined" &&
  window.location.hostname !== "127.0.0.1" &&
  window.location.hostname !== "localhost"
    ? "https://telegrambot-1lrq.onrender.com"
    : "http://127.0.0.1:8000");

export function Providers({ children }: { children: React.ReactNode }) {
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  if (!mounted) {
    return null;
  }

  return (
    <TonConnectUIProvider manifestUrl={`${API_BASE}/tonconnect-manifest.json`}>
      {children}
    </TonConnectUIProvider>
  );
}
