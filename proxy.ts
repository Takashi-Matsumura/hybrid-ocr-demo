import { NextResponse, type NextRequest } from "next/server";

// DNS-rebinding guard for the worker relay (/api/w -> 127.0.0.1:8100).
// The rewrite replaces the Host header with the worker's, so the worker's own
// TrustedHostMiddleware cannot see the original Host; check it here.
const ALLOWED = new Set(["localhost", "127.0.0.1", "[::1]"]);

export function proxy(request: NextRequest) {
  const host = request.headers.get("host") ?? "";
  const name = host.startsWith("[") ? host.slice(0, host.indexOf("]") + 1) : host.split(":")[0];
  if (!ALLOWED.has(name)) {
    return new NextResponse("forbidden host", { status: 403 });
  }
  return NextResponse.next();
}

export const config = {
  matcher: "/api/w/:path*",
};
