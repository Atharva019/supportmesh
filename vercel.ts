const apiOrigin = URL.parse(process.env.RENDER_API_ORIGIN ?? "");
if (apiOrigin?.protocol !== "https:" || apiOrigin.href !== `${apiOrigin.origin}/`) {
  throw new Error("Set RENDER_API_ORIGIN to the public HTTPS origin of the Render API.");
}

export const config = {
  framework: null,
  installCommand: "",
  buildCommand: "",
  outputDirectory: "src/supportmesh/api/workspace",
  trailingSlash: false,
  redirects: [
    { source: "/", has: [{ type: "query", key: "view", value: "chat" }], destination: "/demo", permanent: false },
  ],
  rewrites: [
    { source: "/workspace", destination: "/app.html" },
    { source: "/workspace/:asset", destination: "/:asset" },
    { source: "/demo", destination: "/setup.html" },
    { source: "/setup", destination: "/setup.html" },
    { source: "/v1/:path*", destination: `${apiOrigin.origin}/v1/:path*` },
  ],
  headers: [
    {
      source: "/v1/:path*",
      headers: [
        { key: "Cache-Control", value: "private, no-store" },
        { key: "x-vercel-enable-rewrite-caching", value: "0" },
      ],
    },
  ],
};
