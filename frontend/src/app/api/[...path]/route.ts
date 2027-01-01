import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

function getBackendOrigin(): string {
  const origin = process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000";
  return origin.replace(/\/$/, "");
}

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<NextResponse> {
  const { path } = await context.params;
  const targetUrl = `${getBackendOrigin()}/api/${path.join("/")}${req.nextUrl.search}`;

  const headers = new Headers();
  const contentType = req.headers.get("content-type");
  const adminKey = req.headers.get("x-admin-key");
  if (contentType) headers.set("content-type", contentType);
  if (adminKey) headers.set("x-admin-key", adminKey);

  try {
    const body =
      req.method === "GET" || req.method === "HEAD" ? undefined : await req.text();
    const upstream = await fetch(targetUrl, {
      method: req.method,
      headers,
      body,
      cache: "no-store",
    });
    const text = await upstream.text();
    return new NextResponse(text, {
      status: upstream.status,
      headers: {
        "content-type": upstream.headers.get("content-type") || "application/json",
      },
    });
  } catch (err) {
    return NextResponse.json(
      {
        detail: `Local backend unreachable at ${getBackendOrigin()}. Is FastAPI running? (${err instanceof Error ? err.message : "network error"})`,
      },
      { status: 503 }
    );
  }
}

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  return proxyRequest(req, context);
}

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  return proxyRequest(req, context);
}

export async function PUT(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  return proxyRequest(req, context);
}
