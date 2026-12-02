"use client";

import { TonConnectButton, useTonAddress, useTonConnectUI } from "@tonconnect/ui-react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  CreditCard,
  Headphones,
  Keyboard,
  Lock,
  Package,
  QrCode,
  RefreshCw,
  Search,
  ShieldCheck,
  ShoppingBag,
  ShoppingCart,
  Sparkles,
  Truck,
  Wallet,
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
  HapticFeedback?: {
    impactOccurred?: (style: "light" | "medium" | "heavy") => void;
    notificationOccurred?: (type: "error" | "success" | "warning") => void;
  };
  ready?: () => void;
  expand?: () => void;
  openLink?: (url: string) => void;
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

function getCategory(sku: string): string {
  if (sku.includes("KEY")) return "Peripherals";
  if (sku.includes("AUD")) return "Audio";
  if (sku.includes("TON")) return "Web3";
  return "Gear";
}

function ProductIcon({ sku }: { sku: string }) {
  if (sku.includes("KEY")) return <Keyboard size={22} color="var(--wise-lime)" />;
  if (sku.includes("AUD")) return <Headphones size={22} color="var(--wise-lime)" />;
  if (sku.includes("TON")) return <Wallet size={22} color="var(--wise-lime)" />;
  return <Sparkles size={22} color="var(--wise-lime)" />;
}

const PRODUCT_IMAGES: Record<string, string> = {
  "XCH-KEY-01": "/products/XCH-KEY-01.jpg",
  "XCH-AUD-02": "/products/XCH-AUD-02.jpg",
  "XCH-TON-03": "/products/XCH-TON-03.jpg",
};

function ProductThumb({ sku, title, size = 64 }: { sku: string; title: string; size?: number }) {
  const src = PRODUCT_IMAGES[sku];
  if (!src) {
    return (
      <div
        style={{
          width: size,
          height: size,
          borderRadius: 14,
          background: "var(--wise-forest-soft)",
          border: "1px solid rgba(159,232,112,0.22)",
          display: "grid",
          placeItems: "center",
          flexShrink: 0,
        }}
      >
        <ProductIcon sku={sku} />
      </div>
    );
  }
  return (
    <img
      src={src}
      alt={title}
      width={size}
      height={size}
      style={{
        width: size,
        height: size,
        borderRadius: 14,
        objectFit: "cover",
        border: "1px solid var(--wise-border)",
        flexShrink: 0,
      }}
    />
  );
}

const TIMELINE_STEPS = ["Paid", "Escrow", "Shipped", "Released"] as const;

function getTimelineIndex(status: string): number {
  switch (status) {
    case "PENDING_PAYMENT":
      return 0;
    case "ESCROW_LOCKED":
      return 2;
    case "SHIPPED":
      return 3;
    case "COMPLETED":
      return 4;
    default:
      return 1;
  }
}

export default function MarketplacePage() {
  const tonAddress = useTonAddress();
  const [tonConnectUI] = useTonConnectUI();
  const [mounted, setMounted] = useState(false);
  const [tgUserLabel, setTgUserLabel] = useState<string>("Guest Demo");
  const [tab, setTab] = useState<"shop" | "orders">("shop");
  const [orderFilter, setOrderFilter] = useState<"all" | "active" | "done">("all");
  const [category, setCategory] = useState<string>("All");
  const [products, setProducts] = useState<Product[]>([]);
  const [loadingProducts, setLoadingProducts] = useState(true);
  const [orders, setOrders] = useState<Order[]>([]);
  const [cart, setCart] = useState<Record<string, CartItem>>({});
  const [selectedProduct, setSelectedProduct] = useState<Product | null>(null);
  const [detailQty, setDetailQty] = useState(1);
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
    setLoadingProducts(true);
    try {
      const res = await fetch(`${API_BASE}/api/v1/products`);
      if (res.ok) setProducts(await res.json());
    } catch {
      setToast(`Cannot reach API at ${API_BASE}`);
    } finally {
      setLoadingProducts(false);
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
      const u = tg.initDataUnsafe?.user;
      if (u?.username) setTgUserLabel(`@${u.username}`);
      else if (u?.first_name) setTgUserLabel(u.first_name);
    }
    loadProducts();
    loadOrders();
  }, [loadProducts, loadOrders]);

  const categories = useMemo(() => {
    const cats = new Set(products.map((p) => getCategory(p.sku)));
    return ["All", ...Array.from(cats)];
  }, [products]);

  const filteredProducts = useMemo(() => {
    const q = search.trim().toLowerCase();
    return products.filter((p) => {
      const matchesCat = category === "All" || getCategory(p.sku) === category;
      const matchesQuery =
        !q ||
        p.title.toLowerCase().includes(q) ||
        p.sku.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q);
      return matchesCat && matchesQuery;
    });
  }, [products, search, category]);

  const filteredOrders = useMemo(() => {
    if (orderFilter === "active") {
      return orders.filter((o) =>
        ["PENDING_PAYMENT", "ESCROW_LOCKED", "SHIPPED", "DISPUTED"].includes(o.status)
      );
    }
    if (orderFilter === "done") {
      return orders.filter((o) =>
        ["COMPLETED", "REFUNDED", "PARTIAL_REFUND", "CANCELLED", "EXPIRED"].includes(o.status)
      );
    }
    return orders;
  }, [orders, orderFilter]);

  const cartItems = Object.values(cart);
  const cartCount = cartItems.reduce((sum, item) => sum + item.qty, 0);
  const cartTotalMinor = cartItems.reduce(
    (sum, item) => sum + item.product.price_minor * item.qty,
    0
  );

  function addToCart(product: Product, qtyToAdd = 1) {
    haptic("light");
    setCart((prev) => {
      const existing = prev[product.sku];
      const nextQty = (existing?.qty || 0) + qtyToAdd;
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

      if (data.checkout_url) {
        setToast(`Redirecting to ${paymentRail.toUpperCase()} checkout...`);
        const tg = window.Telegram?.WebApp;
        if (tg?.openLink) {
          tg.openLink(data.checkout_url);
        } else {
          window.location.href = data.checkout_url;
        }
      } else if (data.ton_intent?.contract_address) {
        if (!tonAddress) {
          setToast(`Order ${data.order_code} created. Connect your TON wallet to pay.`);
        } else {
          await tonConnectUI.sendTransaction({
            validUntil: Math.floor(Date.now() / 1000) + 600,
            messages: [
              {
                address: data.ton_intent.contract_address,
                amount: data.ton_intent.amount_nanoton,
              },
            ],
          });
          setToast(`TON transaction sent for ${data.order_code}. Awaiting finality...`);
        }
      } else {
        setToast(`Order ${data.order_code} created (${data.status})`);
      }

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
        padding: "14px 14px calc(96px + env(safe-area-inset-bottom))",
        background: "var(--wise-bg)",
      }}
    >
      {/* Wise-Styled Header */}
      <header
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          paddingBottom: 14,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
          <div
            style={{
              width: 38,
              height: 38,
              borderRadius: 12,
              background: "var(--wise-lime)",
              display: "grid",
              placeItems: "center",
              flexShrink: 0,
            }}
          >
            <ShieldCheck size={21} color="var(--wise-forest)" strokeWidth={2.4} />
          </div>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 17, fontWeight: 800, letterSpacing: "-0.02em" }}>
              Xchange
            </div>
            <div
              style={{
                fontSize: 12,
                color: "var(--wise-muted)",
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
          borderRadius: 14,
          background: "var(--wise-card)",
          border: "1px solid var(--wise-border)",
        }}
      >
        <button
          onClick={() => setTab("shop")}
          style={{
            padding: "10px 12px",
            borderRadius: 10,
            border: "none",
            background: tab === "shop" ? "var(--wise-lime)" : "transparent",
            color: tab === "shop" ? "var(--wise-forest)" : "var(--wise-muted)",
            fontWeight: 700,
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
            padding: "10px 12px",
            borderRadius: 10,
            border: "none",
            background: tab === "orders" ? "var(--wise-lime)" : "transparent",
            color: tab === "orders" ? "var(--wise-forest)" : "var(--wise-muted)",
            fontWeight: 700,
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
            padding: "11px 14px",
            borderRadius: 12,
            background: "var(--wise-card-elevated)",
            border: "1px solid var(--wise-lime)",
            color: "var(--wise-text)",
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
            style={{ background: "none", border: "none", color: "var(--wise-muted)", padding: 2 }}
            aria-label="Close notification"
          >
            <X size={15} />
          </button>
        </div>
      )}

      {tab === "shop" ? (
        <div style={{ marginTop: 14 }}>
          {/* Search Bar */}
          <div style={{ display: "flex", gap: 8 }}>
            <div style={{ position: "relative", flex: 1 }}>
              <Search
                size={16}
                color="var(--wise-muted)"
                style={{ position: "absolute", left: 12, top: "50%", transform: "translateY(-50%)" }}
              />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search gear, wallets, audio..."
                style={{
                  width: "100%",
                  padding: "11px 12px 11px 36px",
                  borderRadius: 12,
                  border: "1px solid var(--wise-border)",
                  background: "var(--wise-card)",
                  color: "var(--wise-text)",
                  fontSize: 14,
                  outline: "none",
                }}
              />
            </div>
            <button
              onClick={loadProducts}
              style={{
                padding: "0 13px",
                borderRadius: 12,
                border: "1px solid var(--wise-border)",
                background: "var(--wise-card)",
                color: "var(--wise-muted)",
              }}
              aria-label="Refresh catalog"
            >
              <RefreshCw size={16} />
            </button>
          </div>

          {/* Refero-style Horizontal Category Chips */}
          <div
            style={{
              display: "flex",
              gap: 8,
              overflowX: "auto",
              padding: "12px 0 4px",
              scrollbarWidth: "none",
            }}
          >
            {categories.map((cat) => {
              const active = category === cat;
              return (
                <button
                  key={cat}
                  onClick={() => {
                    haptic("light");
                    setCategory(cat);
                  }}
                  style={{
                    padding: "7px 14px",
                    borderRadius: 999,
                    border: active ? "1px solid var(--wise-lime)" : "1px solid var(--wise-border)",
                    background: active ? "var(--wise-forest-soft)" : "var(--wise-card)",
                    color: active ? "var(--wise-lime)" : "var(--wise-muted)",
                    fontSize: 12,
                    fontWeight: 700,
                    whiteSpace: "nowrap",
                  }}
                >
                  {cat}
                </button>
              );
            })}
          </div>

          {/* Catalog Cards */}
          <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 10 }}>
            {loadingProducts && products.length === 0 ? (
              [1, 2, 3].map((n) => (
                <div
                  key={n}
                  className="skeleton"
                  style={{ height: 132, borderRadius: 16, border: "1px solid var(--wise-border)" }}
                />
              ))
            ) : (
              filteredProducts.map((p) => {
                const inCartQty = cart[p.sku]?.qty || 0;
                return (
                  <div
                    key={p.id}
                    onClick={() => {
                      setSelectedProduct(p);
                      setDetailQty(1);
                    }}
                    style={{
                      background: "var(--wise-card)",
                      border: "1px solid var(--wise-border)",
                      borderRadius: 16,
                      padding: 14,
                      display: "flex",
                      flexDirection: "column",
                      gap: 12,
                      cursor: "pointer",
                    }}
                  >
                    <div style={{ display: "flex", gap: 12, alignItems: "flex-start" }}>
                      <ProductThumb sku={p.sku} title={p.title} size={68} />

                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: 8,
                          }}
                        >
                          <span style={{ fontSize: 11, color: "var(--wise-lime)", fontWeight: 700 }}>
                            {getCategory(p.sku).toUpperCase()} • {p.sku}
                          </span>
                          <span
                            style={{
                              fontSize: 11,
                              padding: "2px 8px",
                              borderRadius: 999,
                              background: "var(--wise-card-elevated)",
                              color: p.available_stock > 0 ? "var(--wise-lime)" : "#f87171",
                              fontWeight: 700,
                            }}
                          >
                            {p.available_stock > 0 ? `${p.available_stock} left` : "Sold out"}
                          </span>
                        </div>
                        <h3 style={{ margin: "4px 0 4px", fontSize: 15, fontWeight: 700 }}>
                          {p.title}
                        </h3>
                        <p
                          style={{
                            margin: 0,
                            fontSize: 13,
                            color: "var(--wise-muted)",
                            lineHeight: 1.4,
                          }}
                        >
                          {p.description}
                        </p>
                      </div>
                    </div>

                    <div
                      onClick={(e) => e.stopPropagation()}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        paddingTop: 10,
                        borderTop: "1px solid var(--wise-border)",
                      }}
                    >
                      <div>
                        <strong style={{ fontSize: 17, letterSpacing: "-0.01em" }}>
                          {formatMoney(p.price_minor, p.currency)}
                        </strong>
                        <div
                          style={{
                            fontSize: 11,
                            color: "var(--wise-muted)",
                            display: "flex",
                            alignItems: "center",
                            gap: 4,
                            marginTop: 2,
                          }}
                        >
                          <Lock size={11} color="var(--wise-lime)" /> Escrow Protected
                        </div>
                      </div>

                      {inCartQty > 0 ? (
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <button
                            onClick={() => updateQty(p.sku, -1)}
                            style={{
                              width: 34,
                              height: 34,
                              borderRadius: 10,
                              border: "1px solid var(--wise-border)",
                              background: "var(--wise-bg)",
                              color: "var(--wise-text)",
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
                              width: 34,
                              height: 34,
                              borderRadius: 10,
                              border: "none",
                              background: "var(--wise-lime)",
                              color: "var(--wise-forest)",
                              fontSize: 16,
                              fontWeight: 800,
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
                            padding: "9px 18px",
                            borderRadius: 999,
                            border: "none",
                            background: p.available_stock > 0 ? "var(--wise-lime)" : "#25332b",
                            color: p.available_stock > 0 ? "var(--wise-forest)" : "var(--wise-muted)",
                            fontWeight: 800,
                            fontSize: 13,
                          }}
                        >
                          {p.available_stock > 0 ? "+ Add" : "Sold Out"}
                        </button>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      ) : (
        /* Orders Tab with Refero-style Timeline & Filters */
        <div style={{ marginTop: 14 }}>
          <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
            {(["all", "active", "done"] as const).map((f) => {
              const active = orderFilter === f;
              return (
                <button
                  key={f}
                  onClick={() => setOrderFilter(f)}
                  style={{
                    padding: "6px 14px",
                    borderRadius: 999,
                    border: active ? "1px solid var(--wise-lime)" : "1px solid var(--wise-border)",
                    background: active ? "var(--wise-forest-soft)" : "var(--wise-card)",
                    color: active ? "var(--wise-lime)" : "var(--wise-muted)",
                    fontSize: 12,
                    fontWeight: 700,
                    textTransform: "capitalize",
                  }}
                >
                  {f}
                </button>
              );
            })}
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {filteredOrders.length === 0 ? (
              <div
                style={{
                  background: "var(--wise-card)",
                  border: "1px solid var(--wise-border)",
                  borderRadius: 16,
                  padding: 28,
                  textAlign: "center",
                  color: "var(--wise-muted)",
                  fontSize: 14,
                }}
              >
                No orders in this view. Pick an item from the Catalog to place an escrow order.
              </div>
            ) : (
              filteredOrders.map((o) => {
                const stepIdx = getTimelineIndex(o.status);
                return (
                  <div
                    key={o.order_id}
                    style={{
                      background: "var(--wise-card)",
                      border: "1px solid var(--wise-border)",
                      borderRadius: 16,
                      padding: 14,
                      display: "flex",
                      flexDirection: "column",
                      gap: 12,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <strong style={{ fontSize: 15 }}>{o.order_code}</strong>
                      <span
                        style={{
                          fontSize: 11,
                          padding: "3px 9px",
                          borderRadius: 999,
                          background: "var(--wise-forest-soft)",
                          color: o.status === "DISPUTED" ? "#f87171" : "var(--wise-lime)",
                          fontWeight: 700,
                        }}
                      >
                        {o.status}
                      </span>
                    </div>

                    <div style={{ fontSize: 13, color: "var(--wise-muted)" }}>
                      <strong style={{ color: "var(--wise-text)" }}>
                        {formatMoney(o.total_minor, o.currency)}
                      </strong>{" "}
                      • {o.payment_rail.toUpperCase()}
                      {o.tracking_number ? ` • Track: ${o.tracking_number}` : ""}
                    </div>

                    {/* 4-Step Visual Escrow Stepper */}
                    {o.status !== "DISPUTED" && (
                      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 6 }}>
                        {TIMELINE_STEPS.map((label, idx) => {
                          const done = idx < stepIdx;
                          return (
                            <div key={label} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                              <div
                                style={{
                                  height: 4,
                                  borderRadius: 999,
                                  background: done ? "var(--wise-lime)" : "var(--wise-border)",
                                }}
                              />
                              <span
                                style={{
                                  fontSize: 10,
                                  fontWeight: 600,
                                  color: done ? "var(--wise-lime)" : "var(--wise-muted)",
                                }}
                              >
                                {label}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    )}

                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      {o.status === "PENDING_PAYMENT" && (
                        <button
                          disabled={busy}
                          onClick={() => simulateHitPayPayment(o.order_id)}
                          style={{
                            flex: 1,
                            padding: "10px 12px",
                            borderRadius: 999,
                            border: "none",
                            background: "var(--wise-lime)",
                            color: "var(--wise-forest)",
                            fontWeight: 800,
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
                            orderAction(o.order_id, "ship", { tracking_number: "SG-WISE-888" })
                          }
                          style={{
                            flex: 1,
                            padding: "10px 12px",
                            borderRadius: 999,
                            border: "none",
                            background: "var(--wise-lime)",
                            color: "var(--wise-forest)",
                            fontWeight: 800,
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
                              padding: "10px 12px",
                              borderRadius: 999,
                              border: "none",
                              background: "var(--wise-lime)",
                              color: "var(--wise-forest)",
                              fontWeight: 800,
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
                              padding: "10px 12px",
                              borderRadius: 999,
                              border: "1px solid #ef4444",
                              background: "transparent",
                              color: "#fca5a5",
                              fontWeight: 700,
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
                );
              })
            )}
          </div>
        </div>
      )}

      {/* Sticky Bottom Cart Bar */}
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
              padding: "14px 18px",
              borderRadius: 999,
              border: "none",
              background: "var(--wise-lime)",
              color: "var(--wise-forest)",
              fontWeight: 800,
              fontSize: 15,
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              boxShadow: "0 12px 28px rgba(0,0,0,0.55)",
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

      {/* Product Detail Bottom Sheet */}
      {selectedProduct && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(0,0,0,0.7)",
            zIndex: 50,
            display: "flex",
            justifyContent: "center",
            alignItems: "flex-end",
          }}
          onClick={() => setSelectedProduct(null)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{
              width: "100%",
              maxWidth: 480,
              background: "var(--wise-card)",
              borderTopLeftRadius: 24,
              borderTopRightRadius: 24,
              borderTop: "1px solid var(--wise-border)",
              padding: "20px 18px calc(22px + env(safe-area-inset-bottom))",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontSize: 12, color: "var(--wise-lime)", fontWeight: 700 }}>
                {getCategory(selectedProduct.sku).toUpperCase()} • {selectedProduct.sku}
              </span>
              <button
                onClick={() => setSelectedProduct(null)}
                style={{ background: "none", border: "none", color: "var(--wise-muted)" }}
              >
                <X size={20} />
              </button>
            </div>

            <div style={{ display: "flex", gap: 14, alignItems: "center", marginTop: 14 }}>
              <ProductThumb sku={selectedProduct.sku} title={selectedProduct.title} size={76} />
              <div>
                <h2 style={{ margin: 0, fontSize: 18 }}>{selectedProduct.title}</h2>
                <div style={{ fontSize: 16, fontWeight: 800, color: "var(--wise-lime)", marginTop: 4 }}>
                  {formatMoney(selectedProduct.price_minor, selectedProduct.currency)}
                </div>
              </div>
            </div>

            <p style={{ color: "var(--wise-muted)", fontSize: 14, lineHeight: 1.5, marginTop: 14 }}>
              {selectedProduct.description}
            </p>

            <div
              style={{
                padding: 12,
                borderRadius: 12,
                background: "var(--wise-forest-soft)",
                border: "1px solid rgba(159,232,112,0.2)",
                fontSize: 12,
                color: "var(--wise-text)",
                display: "flex",
                alignItems: "center",
                gap: 8,
              }}
            >
              <ShieldCheck size={16} color="var(--wise-lime)" />
              Funds are held in Xchange Escrow until you confirm delivery.
            </div>

            <div style={{ display: "flex", gap: 12, marginTop: 18, alignItems: "center" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <button
                  onClick={() => setDetailQty((q) => Math.max(1, q - 1))}
                  style={{
                    width: 38,
                    height: 38,
                    borderRadius: 10,
                    border: "1px solid var(--wise-border)",
                    background: "var(--wise-bg)",
                    color: "var(--wise-text)",
                    fontSize: 17,
                    fontWeight: 700,
                  }}
                >
                  -
                </button>
                <span style={{ minWidth: 20, textAlign: "center", fontWeight: 700 }}>{detailQty}</span>
                <button
                  onClick={() =>
                    setDetailQty((q) => Math.min(selectedProduct.available_stock, q + 1))
                  }
                  style={{
                    width: 38,
                    height: 38,
                    borderRadius: 10,
                    border: "1px solid var(--wise-border)",
                    background: "var(--wise-bg)",
                    color: "var(--wise-text)",
                    fontSize: 17,
                    fontWeight: 700,
                  }}
                >
                  +
                </button>
              </div>

              <button
                disabled={selectedProduct.available_stock <= 0}
                onClick={() => {
                  addToCart(selectedProduct, detailQty);
                  setSelectedProduct(null);
                }}
                style={{
                  flex: 1,
                  padding: "13px 16px",
                  borderRadius: 999,
                  border: "none",
                  background: "var(--wise-lime)",
                  color: "var(--wise-forest)",
                  fontWeight: 800,
                  fontSize: 15,
                }}
              >
                Add • {formatMoney(selectedProduct.price_minor * detailQty, selectedProduct.currency)}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Refero-style Express Checkout Sheet */}
      {cartSheetOpen && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(0,0,0,0.72)",
            zIndex: 55,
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
              background: "var(--wise-card)",
              borderTopLeftRadius: 24,
              borderTopRightRadius: 24,
              borderTop: "1px solid var(--wise-border)",
              padding: "20px 18px calc(22px + env(safe-area-inset-bottom))",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
              <h2 style={{ margin: 0, fontSize: 18 }}>Express Checkout</h2>
              <button
                onClick={() => setCartSheetOpen(false)}
                style={{ background: "none", border: "none", color: "var(--wise-muted)" }}
              >
                <X size={20} />
              </button>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 10, maxHeight: "28vh", overflowY: "auto" }}>
              {cartItems.map(({ product, qty }) => (
                <div
                  key={product.sku}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    fontSize: 14,
                    paddingBottom: 8,
                    borderBottom: "1px solid var(--wise-border)",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600 }}>{product.title}</div>
                    <div style={{ fontSize: 12, color: "var(--wise-muted)" }}>
                      {formatMoney(product.price_minor, product.currency)} × {qty}
                    </div>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <button
                      onClick={() => updateQty(product.sku, -1)}
                      style={{
                        width: 28,
                        height: 28,
                        borderRadius: 8,
                        border: "1px solid var(--wise-border)",
                        background: "var(--wise-bg)",
                        color: "var(--wise-text)",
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
                        borderRadius: 8,
                        border: "1px solid var(--wise-border)",
                        background: "var(--wise-bg)",
                        color: "var(--wise-text)",
                      }}
                    >
                      +
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Visual Payment Rail Selector */}
            <div style={{ marginTop: 14 }}>
              <div style={{ fontSize: 12, color: "var(--wise-muted)", fontWeight: 600, marginBottom: 8 }}>
                Choose payment method
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {[
                  {
                    id: "hitpay" as const,
                    title: "HitPay / PayNow",
                    sub: "Instant SGD QR • 0% escrow fee",
                    icon: <QrCode size={18} color="var(--wise-lime)" />,
                  },
                  {
                    id: "stripe" as const,
                    title: "Stripe Card",
                    sub: "Visa / Mastercard • Instant lock",
                    icon: <CreditCard size={18} color="var(--wise-lime)" />,
                  },
                  {
                    id: "ton" as const,
                    title: "TON Escrow",
                    sub: "On-chain Tact contract • Testnet",
                    icon: <Wallet size={18} color="var(--wise-lime)" />,
                  },
                ].map((rail) => {
                  const active = paymentRail === rail.id;
                  return (
                    <button
                      key={rail.id}
                      onClick={() => setPaymentRail(rail.id)}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        padding: "11px 12px",
                        borderRadius: 12,
                        border: active ? "1.5px solid var(--wise-lime)" : "1px solid var(--wise-border)",
                        background: active ? "var(--wise-forest-soft)" : "var(--wise-bg)",
                        color: "var(--wise-text)",
                        textAlign: "left",
                      }}
                    >
                      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                        {rail.icon}
                        <div>
                          <div style={{ fontSize: 14, fontWeight: 700 }}>{rail.title}</div>
                          <div style={{ fontSize: 11, color: "var(--wise-muted)" }}>{rail.sub}</div>
                        </div>
                      </div>
                      {active && <Check size={16} color="var(--wise-lime)" strokeWidth={3} />}
                    </button>
                  );
                })}
              </div>
            </div>

            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: 12,
                color: "var(--wise-muted)",
                marginTop: 14,
              }}
            >
              <span>Escrow protection fee</span>
              <span style={{ color: "var(--wise-lime)", fontWeight: 700 }}>SGD 0.00</span>
            </div>

            <button
              disabled={busy}
              onClick={handleCheckout}
              style={{
                width: "100%",
                marginTop: 14,
                padding: "14px 16px",
                borderRadius: 999,
                border: "none",
                background: "var(--wise-lime)",
                color: "var(--wise-forest)",
                fontWeight: 800,
                fontSize: 15,
              }}
            >
              {busy ? "Locking Escrow..." : `Pay ${formatMoney(cartTotalMinor, "SGD")}`}
            </button>

            <div
              style={{
                marginTop: 10,
                textAlign: "center",
                fontSize: 11,
                color: "var(--wise-muted)",
                display: "flex",
                justifyContent: "center",
                alignItems: "center",
                gap: 5,
              }}
            >
              <Lock size={11} color="var(--wise-lime)" /> Protected by Xchange Double-Entry Escrow
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
