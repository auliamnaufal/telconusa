import type { NextConfig } from 'next';

// Statis: aplikasi CRM hanya punya rute tetap (tanpa segmen dinamis), jadi seluruh halaman
// diekspor ke `out/` dan disajikan Railway Website (CDN, tanpa container).
const nextConfig: NextConfig = {
  output: 'export',
  trailingSlash: true,
  images: { unoptimized: true },
};

export default nextConfig;
