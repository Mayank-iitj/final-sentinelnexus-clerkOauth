import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";
import { NextResponse } from "next/server";

const isProtectedRoute = createRouteMatcher([
  "/copilot(.*)",
  "/insurance(.*)",
  "/settings(.*)",
]);

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

// Bounded in-memory Edge sliding-window rate limiter per IP for /api/*
const edgeBuckets = new Map<string, number[]>();
const EDGE_WINDOW_MS = 60_000;
const EDGE_MAX_REQ = 120;

function checkEdgeRateLimit(ip: string): boolean {
  const now = Date.now();
  const cutoff = now - EDGE_WINDOW_MS;
  const arr = (edgeBuckets.get(ip) || []).filter((t) => t > cutoff);
  if (arr.length >= EDGE_MAX_REQ) {
    edgeBuckets.set(ip, arr);
    return false;
  }
  arr.push(now);
  edgeBuckets.set(ip, arr);
  if (edgeBuckets.size > 5000) {
    const firstKey = edgeBuckets.keys().next().value;
    if (firstKey) edgeBuckets.delete(firstKey);
  }
  return true;
}

export default clerkMiddleware(async (auth, req) => {
  const pathname = req.nextUrl.pathname;
  const rawUrl = req.nextUrl.href;

  // Block path traversal / null-byte probing at the Edge
  if (
    rawUrl.includes("\0") ||
    pathname.includes("..") ||
    pathname.toLowerCase().includes("%2e%2e") ||
    pathname.includes("\\")
  ) {
    return NextResponse.json({ detail: "Malformed request path" }, { status: 400 });
  }

  // Edge rate limiting & CSRF Origin check on /api/* proxy routes
  if (pathname.startsWith("/api/")) {
    const ip = req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "edge-client";
    if (!checkEdgeRateLimit(ip)) {
      return NextResponse.json(
        { detail: "Rate limit exceeded" },
        { status: 429, headers: { "Retry-After": "60" } }
      );
    }

    if (MUTATING_METHODS.has(req.method)) {
      const origin = req.headers.get("origin");
      if (origin) {
        try {
          const originHost = new URL(origin).host;
          const reqHost = req.headers.get("host") || req.nextUrl.host;
          if (originHost !== reqHost) {
            return NextResponse.json({ detail: "Cross-origin request blocked" }, { status: 403 });
          }
        } catch {
          return NextResponse.json({ detail: "Invalid Origin header" }, { status: 403 });
        }
      }
    }
  }

  if (isProtectedRoute(req)) {
    await auth.protect();
  }

  const res = NextResponse.next();
  res.headers.set("X-Frame-Options", "DENY");
  res.headers.set("X-Content-Type-Options", "nosniff");
  res.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  res.headers.set("Cross-Origin-Resource-Policy", "same-origin");
  res.headers.set("X-Permitted-Cross-Domain-Policies", "none");
  return res;
});

export const config = {
  matcher: [
    // Skip Next.js internals and all static files, unless found in search params
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest|lottie)).*)",
    // Always run for API routes
    "/(api|trpc)(.*)",
  ],
};
