import { rewrite } from "@vercel/functions";

// Forwards /api requests to the backend set in the BACKEND_URL environment variable.
// The browser only ever talks to this site, so the sign-in cookie stays first-party.
export const config = { matcher: "/api/:path*" };

export default function middleware(request: Request) {
  const backend = process.env.BACKEND_URL;
  if (!backend) {
    return new Response(JSON.stringify({ detail: "BACKEND_URL is not configured" }), {
      status: 500,
      headers: { "Content-Type": "application/json" },
    });
  }
  const url = new URL(request.url);
  return rewrite(new URL(url.pathname + url.search, backend));
}
