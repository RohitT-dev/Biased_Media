import type { MetadataRoute } from "next";

/** Installable PWA — the launch "app" (native store apps come later). */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Nazariya",
    short_name: "Nazariya",
    description: "Same news. Different nazariya.",
    start_url: "/",
    display: "standalone",
    background_color: "#fbfaf7",
    theme_color: "#2f5d8a",
    lang: "en-IN",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon-512-maskable.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
