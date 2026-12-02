"use client";

import { TonConnectButton, useTonAddress } from "@tonconnect/ui-react";
import {
  AlertTriangle,
  CheckCircle2,
  Package,
  RefreshCw,
  Search,
  ShieldCheck,
  ShoppingBag,
  ShoppingCart,
  Truck,
  X,
} from "lucide-react";
import React, { useCallback, useEffect, useMemo, useState } from "react";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ||
  (typeof window !== "undefined" &&
  window.location.hostname !== "127.0.0.1" &&
  window.location.hostname !== "localhost"
    ? "https://telegrambot-1lrq.onrender.com"
    : "http://127.0.0.1:8000");
const DEMO_BUYER_ID = "demo-buyer-1001";

interface Product {
  id: string;
  sku: string;
  title: string;
  description: string;
  price_minor: number;
  currency: string;
  available_stock: number;
}

interface Order {
  order_id: string;
  order_code: string;
  status: string;
  payment_rail: string;
  total_minor: number;
  currency: string;
  tx_hash: string | null;
  tracking_number: string | null;
  created_at: string | null;
}

interface CartItem {
  product: Product;
  qty: number;
}

interface TgWebApp {
  initData?: string;
  initDataUnsafe?: {
    user?: { id?: number; first_name?: string; username?: string };
  };
  themeParams?: {
    bg_color?: string;
    secondary_bg_color?: string;
    text_color?: string;
    hint_color?: string;
    button_color?: string;
    button_text_color?: string;
  };
  HapticFeedback?: {
    impactOccurred?: (style: "light" | "medium" | "heavy") => void;
    notificationOccurred?: (type: "error" | "success" | "warning") => void;
  };
  ready?: () => void;
  expand?: () => void;
}

declare global {
  interface Window {
    Telegram?: {
      WebApp?: TgWebApp;
    };
  }
}

function formatMoney(minor: number, currency: string) {
  return `${currency} ${(minor / 100).toFixed(2)}`;
}

export default function MarketplacePage() {
  const tonAddress = useTonAddress();
  const [mounted, setMounted] = useState(false);
  const [tgUserLabel, setTgUserLabel] = useState<string>("Guest Demo");
  const [tab, setTab] = useState<"shop" | "orders">("shop");
  const [products, setProducts] = useState<Product[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [cart, setCart] = useState<Record<string, CartItem>>({});
  const [cartSheetOpen, setCartSheetOpen] = useState(false);
  const [paymentRail, setPaymentRail] = useState<"hitpay" | "stripe" | "ton">("hitpay");
  const [search, setSearch] = useState("");
  const [toast, setToast] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const authHeaders = useCallback((): Record<string, string> => {
    const initData =
      typeof window !== "undefined" ? window.Telegram?.WebApp?.initData : "";
    if (initData) {
      return { Authorization: `tma ${initData}` };
    }
    return {};
  }, []);

  const haptic = useCallback((kind: "light" | "success" | "error") => {
    const hf = typeof window !== "undefined" ? window.Telegram?.WebApp?.HapticFeedback : undefined;
    if (!hf) return;
    if (kind === "light") hf.impactOccurred?.("light");
    else hf.notificationOccurred?.(kind);
  }, []);

  const loadProducts = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/v1/products`);
      if (res.ok) setProducts(await res.json());
    } catch {
      setToast("Cannot reach API at 127.0.0.1:8000");
    }
  }, []);

  const loadOrders = useCallback(async () => {
    try {
      const headers = authHeaders();
      const query = headers.Authorization
        ? ""
        : `?buyer_telegram_id=${encodeURIComponent(DEMO_BUYER_ID)}`;
      const res = await fetch(`${API_BASE}/api/v1/orders${query}`, { headers });
      if (res.ok) setOrders(await res.json());
    } catch {
      /* ignore */
    }
  }, [authHeaders]);

  useEffect(() => {
    setMounted(true);
    const tg = window.Telegram?.WebApp;
    if (tg) {
      tg.ready?.();
      tg.expand?.();

      const tp = tg.themeParams;
      if (tp) {
        const root = document.documentElement.style;
        if (tp.bg_color) root.setProperty("--tg-bg", tp.bg_color);
        if (tp.secondary_bg_color) root.setProperty("--tg-card", tp.secondary_bg_color);
        if (tp.text_color) root.setProperty("--tg-text", tp.text_color);
        if (tp.hint_color) root.setProperty("--tg-hint", tp.hint_color);
        if (tp.button_color) root.setProperty("--tg-accent", tp.button_color);
        if (tp.button_text_color) root.setProperty("--tg-btn-text", tp.button_text_color);
      }

      const u = tg.initDataUnsafe?.user;
      if (u?.username) setTgUserLabel(`@${u.username}`);
      else if (u?.first_name) setTgUserLabel(u.first_name);
    }
    loadProducts();
    loadOrders();
  }, [loadProducts, loadOrders]);

  const filteredProducts = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return products;
    return products.filter(
      (p) =>
        p.title.toLowerCase().includes(q) ||
        p.sku.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q)
    );
  }, [products, search]);

  const cartItems = Object.values(cart);
  const cartCount = cartItems.reduce((sum, item) => sum + item.qty, 0);
  const cartTotalMinor = cartItems.reduce(
    (sum, item) => sum + item.product.price_minor * item.qty,
    0
  );

  function addToCart(product: Product) {
    haptic("light");
    setCart((prev) => {
      const existing = prev[product.sku];
      const nextQty = (existing?.qty || 0) + 1;
      if (nextQty > product.available_stock) {
        haptic("error");
        setToast(`Only ${product.available_stock} unit(s) left for ${product.sku}`);
        return prev;
      }
      return { ...prev, [product.sku]: { product, qty: nextQty } };
    });
  }

  function updateQty(sku: string, delta: number) {
    haptic("light");
    setCart((prev) => {
      const existing = prev[sku];
      if (!existing) return prev;
      const nextQty = existing.qty + delta;
      if (nextQty <= 0) {
        const copy = { ...prev };
        delete copy[sku];
        return copy;
      }
      if (nextQty > existing.product.available_stock) {
        haptic("error");
        return prev;
      }
      return { ...prev, [sku]: { ...existing, qty: nextQty } };
    });
  }

  async function handleCheckout() {
    if (cartItems.length === 0) return;
    setBusy(true);
    setToast(null);
    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        "Idempotency-Key": `tma-${crypto.randomUUID()}`,
        ...authHeaders(),
      };
      const body: Record<string, unknown> = {
        items: cartItems.map((i) => ({ sku: i.product.sku, qty: i.qty })),
        payment_rail: paymentRail,
        currency: "SGD",
      };
      if (!headers.Authorization) {
        body.buyer_telegram_id = DEMO_BUYER_ID;
      }
      const res = await fetch(`${API_BASE}/api/v1/orders/checkout`, {
        method: "POST",
        headers,
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (!res.ok) {
        haptic("error");
        setToast(data.detail || "Checkout failed");
        return;
      }
      haptic("success");
      setCart({});
      setCartSheetOpen(false);
      setToast(`Order ${data.order_code} created (${data.status})`);
      setTab("orders");
      await Promise.all([loadProducts(), loadOrders()]);
    } finally {
      setBusy(false);
    }
  }

  async function simulateHitPayPayment(orderId: string) {
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/hitpay/webhook`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status: "completed",
          reference_number: orderId,
          payment_id: `tma_demo_${Date.now()}`,
        }),
      });
      const data = await res.json();
      if (res.ok) {
        haptic("success");
        setToast(`Payment confirmed (${data.status}) — funds locked in escrow`);
      } else {
        haptic("error");
        setToast(data.detail || "Webhook failed");
      }
      await Promise.all([loadProducts(), loadOrders()]);
    } finally {
      setBusy(false);
    }
  }

  async function orderAction(
    orderId: string,
    endpoint: "ship" | "confirm-delivery" | "dispute",
    body?: Record<string, unknown>
  ) {
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/v1/orders/${orderId}/${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: body ? JSON.stringify(body) : undefined,
      });
      const data = await res.json();
      if (res.ok) {
        haptic("success");
        setToast(`Order updated: ${data.status}`);
      } else {
        haptic("error");
        setToast(data.detail || "Action failed");
      }
      await loadOrders();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      style={{
        maxWidth: 480,
        margin: "0 auto",
        minHeight: "100dvh",
        padding: "12px 14px calc(92px + env(safe-area-inset-bottom))",
        background: "var(--tg-bg)",
      }}
    >
      {/* Compact Telegram Mini App Header */}
      <header
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          paddingBottom: 12,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
          <div
            style={{
              width: 36,
              height: 36,
              borderRadius: 10,
              background: "var(--tg-accent)",
              display: "grid",
              placeItems: "center",
              flexShrink: 0,
            }}
          >
            <ShieldCheck size={20} color="var(--tg-btn-text)" />
          </div>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 16, fontWeight: 700, whiteSpace: "nowrap" }}>
              Xchange Store
            </div>
            <div
              style={{
                fontSize: 11,
                color: "var(--tg-hint)",
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {tgUserLabel}
              {mounted && tonAddress
                ? ` • ${tonAddress.slice(0, 4)}...${tonAddress.slice(-4)}`
                : ""}
            </div>
          </div>
        </div>

        <div style={{ flexShrink: 0 }}>{mounted && <TonConnectButton />}</div>
      </header>

      {/* Segmented Control Tabs */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "1fr 1fr",
          gap: 6,
          padding: 4,
          borderRadius: 12,
          background: "var(--tg-card)",
          border: "1px solid var(--tg-border)",
        }}
      >
        <button
          onClick={() => setTab("shop")}
          style={{
            padding: "9px 10px",
            borderRadius: 9,
            border: "none",
            background: tab === "shop" ? "var(--tg-accent)" : "transparent",
            color: tab === "shop" ? "var(--tg-btn-text)" : "var(--tg-hint)",
            fontWeight: 600,
            fontSize: 13,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: 6,
          }}
        >
          <ShoppingBag size={15} /> Catalog
        </button>
        <button
          onClick={() => {
            setTab("orders");
            loadOrders();
          }}
          style={{
            padding: "9px 10px",
            borderRadius: 9,
            border: "none",
            background: tab === "orders" ? "var(--tg-accent)" : "transparent",
            color: tab === "orders" ? "var(--tg-btn-text)" : "var(--tg-hint)",
            fontWeight: 600,
            fontSize: 13,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: 6,
          }}
        >
          <Package size={15} /> Orders ({orders.length})
        </button>
      </div>

      {/* Toast Banner */}
      {toast && (
        <div
          style={{
            marginTop: 12,
            padding: "10px 12px",
            borderRadius: 10,
            background: "var(--tg-card-elevated)",
            border: "1px solid var(--tg-accent)",
            color: "var(--tg-text)",
            fontSize: 13,
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 8,
          }}
        >
          <span>{toast}</span>
          <button
            onClick={() => setToast(null)}
            style={{ background: "none", border: "none", color: "var(--tg-hint)", padding: 2 }}
            aria-label="Close notification"
          >
            <X size={15} />
          </button>
        </div>
      )}

      {tab === "shop" ? (
        <div style={{ marginTop: 12 }}>
          {/* Search Bar */}
          <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
            <div style={{ position: "relative", flex: 1 }}>
              <Search
                size={15}
                color="var(--tg-hint)"
                style={{ position: "absolute", left: 11, top: "50%", transform: "translateY(-50%)" }}
              />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search catalog..."
                style={{
                  width: "100%",
                  padding: "10px 12px 10px 34px",
                  borderRadius: 10,
                  border: "1px solid var(--tg-border)",
                  background: "var(--tg-card)",
                  color: "var(--tg-text)",
                  fontSize: 14,
                }}
              />
            </div>
            <button
              onClick={loadProducts}
              style={{
                padding: "0 12px",
                borderRadius: 10,
                border: "1px solid var(--tg-border)",
                background: "var(--tg-card)",
                color: "var(--tg-hint)",
              }}
              aria-label="Refresh catalog"
            >
              <RefreshCw size={16} />
            </button>
          </div>

          {/* Mobile-first Catalog List */}
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {filteredProducts.map((p) => {
              const inCartQty = cart[p.sku]?.qty || 0;
              return (
                <div
                  key={p.id}
                  style={{
                    background: "var(--tg-card)",
                    border: "1px solid var(--tg-border)",
                    borderRadius: 14,
                    padding: 14,
                    display: "flex",
                    flexDirection: "column",
                    gap: 10,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <div>
                      <div style={{ fontSize: 11, color: "var(--tg-accent)", fontWeight: 700 }}>
                        {p.sku}
                      </div>
                      <h3 style={{ margin: "2px 0 4px", fontSize: 15, fontWeight: 600 }}>
                        {p.title}
                      </h3>
                    </div>
                    <span
                      style={{
                        alignSelf: "flex-start",
                        fontSize: 11,
                        padding: "3px 8px",
                        borderRadius: 999,
                        background: "var(--tg-card-elevated)",
                        color: p.available_stock > 0 ? "#4ade80" : "#f87171",
                        fontWeight: 600,
                        whiteSpace: "nowrap",
                      }}
                    >
                      {p.available_stock > 0 ? `${p.available_stock} left` : "Sold out"}
                    </span>
                  </div>

                  <p style={{ margin: 0, fontSize: 13, color: "var(--tg-hint)", lineHeight: 1.4 }}>
                    {p.description}
                  </p>

                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      paddingTop: 8,
                      borderTop: "1px solid var(--tg-border)",
                    }}
                  >
                    <strong style={{ fontSize: 16 }}>
                      {formatMoney(p.price_minor, p.currency)}
                    </strong>

                    {inCartQty > 0 ? (
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <button
                          onClick={() => updateQty(p.sku, -1)}
                          style={{
                            width: 32,
                            height: 32,
                            borderRadius: 8,
                            border: "1px solid var(--tg-border)",
                            background: "var(--tg-bg)",
                            color: "var(--tg-text)",
                            fontSize: 16,
                            fontWeight: 700,
                          }}
                        >
                          -
                        </button>
                        <span style={{ minWidth: 18, textAlign: "center", fontWeight: 700 }}>
                          {inCartQty}
                        </span>
                        <button
                          disabled={inCartQty >= p.available_stock}
                          onClick={() => updateQty(p.sku, 1)}
                          style={{
                            width: 32,
                            height: 32,
                            borderRadius: 8,
                            border: "none",
                            background: "var(--tg-accent)",
                            color: "var(--tg-btn-text)",
                            fontSize: 16,
                            fontWeight: 700,
                          }}
                        >
                          +
                        </button>
                      </div>
                    ) : (
                      <button
                        disabled={p.available_stock <= 0}
                        onClick={() => addToCart(p)}
                        style={{
                          padding: "8px 16px",
                          borderRadius: 10,
                          border: "none",
                          background: p.available_stock > 0 ? "var(--tg-accent)" : "#334155",
                          color: "var(--tg-btn-text)",
                          fontWeight: 600,
                          fontSize: 13,
                        }}
                      >
                        {p.available_stock > 0 ? "+ Add" : "Sold Out"}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ) : (
        /* Orders Tab */
        <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 10 }}>
          {orders.length === 0 ? (
            <div
              style={{
                background: "var(--tg-card)",
                border: "1px solid var(--tg-border)",
                borderRadius: 14,
                padding: 28,
                textAlign: "center",
                color: "var(--tg-hint)",
                fontSize: 14,
              }}
            >
              No orders yet. Pick an item from the Catalog to place an escrow order.
            </div>
          ) : (
            orders.map((o) => (
              <div
                key={o.order_id}
                style={{
                  background: "var(--tg-card)",
                  border: "1px solid var(--tg-border)",
                  borderRadius: 14,
                  padding: 14,
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong style={{ fontSize: 15 }}>{o.order_code}</strong>
                  <span
                    style={{
                      fontSize: 11,
                      padding: "3px 8px",
                      borderRadius: 999,
                      background: "var(--tg-card-elevated)",
                      color: "#38bdf8",
                      fontWeight: 700,
                    }}
                  >
                    {o.status}
                  </span>
                </div>

                <div style={{ fontSize: 13, color: "var(--tg-hint)" }}>
                  {formatMoney(o.total_minor, o.currency)} • {o.payment_rail.toUpperCase()}
                  {o.tracking_number ? ` • Tracking: ${o.tracking_number}` : ""}
                </div>

                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  {o.status === "PENDING_PAYMENT" && (
                    <button
                      disabled={busy}
                      onClick={() => simulateHitPayPayment(o.order_id)}
                      style={{
                        flex: 1,
                        padding: "9px 12px",
                        borderRadius: 9,
                        border: "none",
                        background: "#22c55e",
                        color: "#052e16",
                        fontWeight: 700,
                        fontSize: 13,
                      }}
                    >
                      Simulate Payment Webhook
                    </button>
                  )}
                  {o.status === "ESCROW_LOCKED" && (
                    <button
                      disabled={busy}
                      onClick={() =>
                        orderAction(o.order_id, "ship", { tracking_number: "SG-TMA-888" })
                      }
                      style={{
                        flex: 1,
                        padding: "9px 12px",
                        borderRadius: 9,
                        border: "none",
                        background: "var(--tg-accent)",
                        color: "var(--tg-btn-text)",
                        fontWeight: 600,
                        fontSize: 13,
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        gap: 6,
                      }}
                    >
                      <Truck size={15} /> Mark Shipped
                    </button>
                  )}
                  {o.status === "SHIPPED" && (
                    <>
                      <button
                        disabled={busy}
                        onClick={() => orderAction(o.order_id, "confirm-delivery")}
                        style={{
                          flex: 1,
                          padding: "9px 12px",
                          borderRadius: 9,
                          border: "none",
                          background: "#22c55e",
                          color: "#052e16",
                          fontWeight: 700,
                          fontSize: 13,
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "center",
                          gap: 6,
                        }}
                      >
                        <CheckCircle2 size={15} /> Confirm Delivery
                      </button>
                      <button
                        disabled={busy}
                        onClick={() =>
                          orderAction(o.order_id, "dispute", {
                            reason: "Dispute opened from Telegram Mini App",
                          })
                        }
                        style={{
                          padding: "9px 12px",
                          borderRadius: 9,
                          border: "1px solid #ef4444",
                          background: "transparent",
                          color: "#fca5a5",
                          fontWeight: 600,
                          fontSize: 13,
                          display: "flex",
                          alignItems: "center",
                          gap: 5,
                        }}
                      >
                        <AlertTriangle size={14} /> Dispute
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {/* Sticky Bottom Cart Bar (Telegram Mini App Style) */}
      {tab === "shop" && cartCount > 0 && (
        <div
          style={{
            position: "fixed",
            left: "50%",
            transform: "translateX(-50%)",
            bottom: "calc(12px + env(safe-area-inset-bottom))",
            width: "calc(100% - 28px)",
            maxWidth: 452,
            zIndex: 40,
          }}
        >
          <button
            onClick={() => setCartSheetOpen(true)}
            style={{
              width: "100%",
              padding: "13px 16px",
              borderRadius: 14,
              border: "none",
              background: "var(--tg-accent)",
              color: "var(--tg-btn-text)",
              fontWeight: 700,
              fontSize: 15,
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              boxShadow: "0 10px 25px rgba(0,0,0,0.45)",
            }}
          >
            <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <ShoppingCart size={18} />
              View Cart ({cartCount})
            </span>
            <span>{formatMoney(cartTotalMinor, "SGD")} →</span>
          </button>
        </div>
      )}

      {/* Slide-Up Checkout Sheet */}
      {cartSheetOpen && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(0,0,0,0.65)",
            zIndex: 50,
            display: "flex",
            justifyContent: "center",
            alignItems: "flex-end",
          }}
          onClick={() => setCartSheetOpen(false)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{
              width: "100%",
              maxWidth: 480,
              background: "var(--tg-card)",
              borderTopLeftRadius: 20,
              borderTopRightRadius: 20,
              borderTop: "1px solid var(--tg-border)",
              padding: "18px 16px calc(20px + env(safe-area-inset-bottom))",
            }}
          >
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                marginBottom: 14,
              }}
            >
              <h2 style={{ margin: 0, fontSize: 17 }}>Checkout</h2>
              <button
                onClick={() => setCartSheetOpen(false)}
                style={{ background: "none", border: "none", color: "var(--tg-hint)" }}
              >
                <X size={20} />
              </button>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 10, maxHeight: "35vh", overflowY: "auto" }}>
              {cartItems.map(({ product, qty }) => (
                <div
                  key={product.sku}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    fontSize: 14,
                    paddingBottom: 8,
                    borderBottom: "1px solid var(--tg-border)",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600 }}>{product.title}</div>
                    <div style={{ fontSize: 12, color: "var(--tg-hint)" }}>
                      {formatMoney(product.price_minor, product.currency)} × {qty}
                    </div>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <button
                      onClick={() => updateQty(product.sku, -1)}
                      style={{
                        width: 28,
                        height: 28,
                        borderRadius: 7,
                        border: "1px solid var(--tg-border)",
                        background: "var(--tg-bg)",
                        color: "var(--tg-text)",
                      }}
                    >
                      -
                    </button>
                    <span>{qty}</span>
                    <button
                      onClick={() => updateQty(product.sku, 1)}
                      style={{
                        width: 28,
                        height: 28,
                        borderRadius: 7,
                        border: "1px solid var(--tg-border)",
                        background: "var(--tg-bg)",
                        color: "var(--tg-text)",
                      }}
                    >
                      +
                    </button>
                  </div>
                </div>
              ))}
            </div>

            <div style={{ marginTop: 14 }}>
              <label style={{ display: "block", fontSize: 12, color: "var(--tg-hint)", marginBottom: 6 }}>
                Payment Rail
              </label>
              <select
                value={paymentRail}
                onChange={(e) => setPaymentRail(e.target.value as "hitpay" | "stripe" | "ton")}
                style={{
                  width: "100%",
                  padding: "10px 12px",
                  borderRadius: 10,
                  border: "1px solid var(--tg-border)",
                  background: "var(--tg-bg)",
                  color: "var(--tg-text)",
                  fontSize: 14,
                }}
              >
                <option value="hitpay">HitPay / PayNow (SGD)</option>
                <option value="stripe">Stripe Card (SGD)</option>
                <option value="ton">TON Escrow (Testnet)</option>
              </select>
            </div>

            <button
              disabled={busy}
              onClick={handleCheckout}
              style={{
                width: "100%",
                marginTop: 16,
                padding: "13px 16px",
                borderRadius: 12,
                border: "none",
                background: "var(--tg-accent)",
                color: "var(--tg-btn-text)",
                fontWeight: 700,
                fontSize: 15,
              }}
            >
              {busy ? "Processing..." : `Pay ${formatMoney(cartTotalMinor, "SGD")}`}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
