/**
 * Razorpay hosted checkout loader (test mode until live keys are configured).
 *
 * The wallet is credited only by the backend's signature-verified webhook;
 * the checkout success callback is informational and never credits anything.
 */

declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => { open: () => void };
  }
}

const SCRIPT_SRC = "https://checkout.razorpay.com/v1/checkout.js";

export function loadRazorpay(): Promise<boolean> {
  if (window.Razorpay) return Promise.resolve(true);
  return new Promise((resolve) => {
    const existing = document.querySelector<HTMLScriptElement>(`script[src="${SCRIPT_SRC}"]`);
    if (existing) {
      existing.addEventListener("load", () => resolve(Boolean(window.Razorpay)), { once: true });
      existing.addEventListener("error", () => resolve(false), { once: true });
      return;
    }
    const script = document.createElement("script");
    script.src = SCRIPT_SRC;
    script.async = true;
    script.onload = () => resolve(Boolean(window.Razorpay));
    script.onerror = () => resolve(false);
    document.body.appendChild(script);
  });
}

export interface CheckoutOptions {
  keyId: string;
  orderId: string;
  amountMinor: number;
  currency: string;
  onSuccess: (paymentId: string) => void;
  onDismiss: () => void;
}

export async function openCheckout(options: CheckoutOptions): Promise<boolean> {
  const loaded = await loadRazorpay();
  if (!loaded || !window.Razorpay) return false;
  const checkout = new window.Razorpay({
    key: options.keyId,
    order_id: options.orderId,
    amount: options.amountMinor,
    currency: options.currency,
    name: "AI Provider Gateway",
    description: "Wallet top-up",
    handler: (response: { razorpay_payment_id?: string }) => {
      options.onSuccess(response.razorpay_payment_id ?? "");
    },
    modal: { ondismiss: options.onDismiss },
    theme: { color: "#0f172a" },
  });
  checkout.open();
  return true;
}
