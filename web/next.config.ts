import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  // While developing, let phones and tablets on the practice Wi-Fi open the
  // website (e.g. http://192.168.0.10:3000). Next.js otherwise blocks its
  // live-reload connection from any address other than localhost.
  allowedDevOrigins: ["127.0.0.1", "192.168.*.*", "10.*.*.*", "172.*.*.*"],
};

export default nextConfig;
