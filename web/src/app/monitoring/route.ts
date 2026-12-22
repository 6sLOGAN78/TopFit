// Same-origin Sentry tunnel, so the CSP keeps connect-src 'self'. Sentry's own
// `tunnelRoute` also forwards the visitor's IP, user agent and referrer; this does not.
import * as Sentry from "@sentry/nextjs";

const MAX_BYTES = 200_000;

export async function POST(request: Request): Promise<Response> {
  // No client means no DSN: behave as if the route did not exist.
  if (!Sentry.getClient()) return new Response(null, { status: 404 });
  const body = await request.arrayBuffer();
  if (body.byteLength > MAX_BYTES) return new Response(null, { status: 413 });
  // The SDK forwards only envelopes addressed to the server's own DSN.
  return Sentry.handleTunnelRequest(
    new Request(request.url, {
      method: "POST",
      headers: {
        "content-type": "application/x-sentry-envelope",
        "content-length": String(body.byteLength),
      },
      body,
    }),
  );
}
