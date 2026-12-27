/** @type {import('next').NextConfig} */
const nextConfig = {
  // Static export: the app is one client-side page that talks to the API directly,
  // so it can be hosted as plain files (Render static site, free tier).
  output: "export",
  // /admin/ -> admin/index.html, which static hosts (S3, nginx, Render) serve without rewrites.
  trailingSlash: true,
  images: { unoptimized: true },
};

export default nextConfig;
