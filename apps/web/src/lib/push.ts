import { browserApi } from "./api";

const KEY = "nz_push_topics";

export function pushSupported(): boolean {
  return typeof window !== "undefined" && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

/** iOS only allows web push for PWAs added to the Home Screen. */
export function needsInstallForPush(): boolean {
  if (typeof window === "undefined") return false;
  const ios = /iPad|iPhone|iPod/.test(navigator.userAgent);
  const standalone = window.matchMedia("(display-mode: standalone)").matches;
  return ios && !standalone;
}

export function savedTopics(): string[] {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "[]") as string[];
  } catch {
    return [];
  }
}

function saveTopics(topics: string[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(topics));
  } catch {
    /* private mode */
  }
}

function urlBase64ToUint8Array(base64: string): Uint8Array<ArrayBuffer> {
  const padding = "=".repeat((4 - (base64.length % 4)) % 4);
  const raw = atob((base64 + padding).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

export async function subscribeToTopic(topic: string, lang: "en" | "hi"): Promise<string[]> {
  const permission = await Notification.requestPermission();
  if (permission !== "granted") throw new Error("Notifications are blocked for this site.");
  const reg = await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  if (!sub) {
    const { key } = await browserApi.public.vapidPublicKey();
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(key) });
  }
  const json = sub.toJSON() as { endpoint: string; keys: { p256dh: string; auth: string } };
  const res = await browserApi.public.pushSubscribe({ subscription: json, topics: [topic], lang });
  saveTopics(res.topics);
  return res.topics;
}

export async function unsubscribeFromTopic(topic: string): Promise<string[]> {
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.getSubscription();
  const remaining = savedTopics().filter((t) => t !== topic);
  if (sub) {
    await browserApi.public.pushUnsubscribe({ endpoint: sub.endpoint, topics: [topic] });
    if (remaining.length === 0) await sub.unsubscribe();
  }
  saveTopics(remaining);
  return remaining;
}
