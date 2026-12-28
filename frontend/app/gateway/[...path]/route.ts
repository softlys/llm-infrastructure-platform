import { NextRequest, NextResponse } from "next/server";

const name = "relay_session";
// A narrow, streaming proxy keeps upstream bearer credentials out of browser JS.
async function relay(
  req: NextRequest,
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  if (!path.every((s) => /^[a-zA-Z0-9_-]+$/.test(s)))
    return new NextResponse(null, { status: 404 });
  if (
    req.method !== "GET" &&
    (req.headers.get("x-relay") !== "console" ||
      ["cross-site", "same-site"].includes(
        req.headers.get("sec-fetch-site") ?? "",
      ))
  )
    return new NextResponse(null, { status: 403 });
  const token = req.cookies.get(name)?.value;
  const endpoint = path.join("/");
  const login = endpoint === "auth/login";
  if (!login && !token)
    return NextResponse.json(
      { detail: "Sign in to continue." },
      { status: 401 },
    );
  const url =
    (process.env.API_ORIGIN || "http://127.0.0.1:8100") +
    "/v1/" +
    endpoint +
    req.nextUrl.search;
  const headers = new Headers({ "Content-Type": "application/json" });
  if (token && !login) headers.set("Authorization", "Bearer " + token);
  let upstream: Response;
  try {
    upstream = await fetch(url, {
      method: req.method,
      headers,
      cache: "no-store",
      redirect: "error",
      signal: req.signal,
      ...(req.body ? { body: req.body, duplex: "half" as const } : {}),
    });
  } catch {
    return NextResponse.json(
      { detail: "Gateway unreachable. Verify API_ORIGIN and API readiness." },
      { status: 502 },
    );
  }
  const outHeaders = {
    "Cache-Control": "no-store",
    "Content-Type": upstream.headers.get("content-type") || "application/json",
    "X-Accel-Buffering": "no",
  };
  if (login && upstream.ok) {
    const { user, access_token } = await upstream.json();
    const res = NextResponse.json(user, { headers: outHeaders });
    res.cookies.set(name, access_token, {
      httpOnly: true,
      sameSite: "strict",
      secure: process.env.COOKIE_SECURE === "true",
      path: "/gateway",
    });
    return res;
  }
  const response = new NextResponse(upstream.body, {
    status: upstream.status,
    headers: outHeaders,
  });
  if (endpoint === "auth/logout" || upstream.status === 401)
    response.cookies.set(name, "", { maxAge: 0, path: "/gateway" });
  return response;
}
export { relay as GET, relay as POST, relay as PATCH, relay as DELETE };
