import { NextResponse, type NextRequest } from "next/server";

// DNS-rebinding guard. The app is local-only, so the Host check runs for EVERY
// request (no matcher): a path-based matcher could disagree with the /api/w
// rewrite on case or encoding and let a relayed request skip the check.
// The rewrite also replaces the Host header with the worker's, so the worker's
// own TrustedHostMiddleware cannot see the original Host; it must be checked here.
const ALLOWED = new Set(["localhost", "127.0.0.1", "[::1]"]);

export function proxy(request: NextRequest) {
  const host = (request.headers.get("host") ?? "").toLowerCase();
  const name = host.startsWith("[") ? host.slice(0, host.indexOf("]") + 1) : host.split(":")[0];
  if (!ALLOWED.has(name)) {
    return new NextResponse("forbidden host", { status: 403 });
  }
  return NextResponse.next();
}
