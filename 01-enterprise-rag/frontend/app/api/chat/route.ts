import { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const AGENT_ENDPOINT = process.env.AGENT_ENDPOINT?.replace(/\/$/, "");

type Body = {
  messages: { role: string; content: string }[];
  context: { tenant_id: string; department: string; roles: string[] };
};

function enc(obj: unknown): Uint8Array {
  return new TextEncoder().encode(JSON.stringify(obj) + "\n");
}

export async function POST(req: NextRequest) {
  const body = (await req.json()) as Body;

  // ---- Proxy mode: stream the real AgentCore AG-UI endpoint ----
  if (AGENT_ENDPOINT) {
    const upstream = await fetch(`${AGENT_ENDPOINT}/invocations`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!upstream.ok || !upstream.body) {
      return new Response(
        enc({ type: "RUN_ERROR", message: `agent ${upstream.status}` }),
        { headers: { "content-type": "application/x-ndjson" } }
      );
    }
    // Convert upstream SSE ("data: {...}") into newline-delimited JSON for the client.
    const reader = upstream.body.getReader();
    const decoder = new TextDecoder();
    const stream = new ReadableStream({
      async pull(controller) {
        const { done, value } = await reader.read();
        if (done) {
          controller.close();
          return;
        }
        for (const line of decoder.decode(value, { stream: true }).split("\n")) {
          const t = line.trim();
          if (t.startsWith("data:")) controller.enqueue(enc(JSON.parse(t.slice(5).trim())));
        }
      },
    });
    return new Response(stream, { headers: { "content-type": "application/x-ndjson" } });
  }

  // ---- Mock mode: no AWS required, demonstrates the full event sequence ----
  return new Response(mockStream(body), {
    headers: { "content-type": "application/x-ndjson", "cache-control": "no-cache" },
  });
}

function mockStream(body: Body): ReadableStream {
  const question = body.messages.at(-1)?.content ?? "";
  const dept = body.context.department;
  const isCustomer = dept === "customer" && (body.context.roles?.length ?? 0) === 0;

  // Simple canned grounding so the UI is fully exercisable offline.
  const refuse = /interplanetary|secret|salary of the ceo/i.test(question);
  const answer = refuse
    ? "I couldn't find this in the available policy documents."
    : `Based on the ICICI policy documents, ${isCustomer ? "the publicly available" : `the ${dept}`} policy states the following. [1] The applicable limits, waiting periods and eligibility are set out in the referenced clause. For exact figures, the cited document is authoritative. [2]`;

  const citations = refuse
    ? []
    : [
        {
          marker: 1,
          document: isCustomer ? "health-insurance-policy.pdf" : `${dept}-policy.pdf`,
          s3_uri: `s3://pinpole-rag-docs/tenants/icici/${isCustomer ? "public" : dept}/doc.pdf`,
          score: 0.84,
          snippet:
            "This clause sets out the applicable waiting period, limits and eligibility criteria under the policy...",
          metadata: { tenant_id: "icici", department: isCustomer ? "public" : dept },
        },
        {
          marker: 2,
          document: isCustomer ? "policy-terms.pdf" : `${dept}-handbook.pdf`,
          s3_uri: `s3://pinpole-rag-docs/tenants/icici/${isCustomer ? "public" : dept}/terms.pdf`,
          score: 0.71,
          snippet: "Definitions and exclusions referenced by the main clause...",
          metadata: { tenant_id: "icici", department: isCustomer ? "public" : dept },
        },
      ];

  const words = answer.split(" ");
  return new ReadableStream({
    async start(controller) {
      const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
      controller.enqueue(enc({ type: "RUN_STARTED" }));
      controller.enqueue(
        enc({
          type: "CUSTOM",
          name: "retrieval",
          value: {
            candidates: refuse ? 0 : 25,
            search_type: "HYBRID",
            reranked: true,
            department: dept,
            filter: { note: "mock — real filter built in agent/acl.py" },
          },
        })
      );
      controller.enqueue(enc({ type: "TEXT_MESSAGE_START", messageId: "mock" }));
      for (const w of words) {
        controller.enqueue(enc({ type: "TEXT_MESSAGE_CONTENT", delta: w + " " }));
        await sleep(28);
      }
      controller.enqueue(enc({ type: "TEXT_MESSAGE_END" }));
      controller.enqueue(enc({ type: "CUSTOM", name: "citations", value: citations }));
      controller.enqueue(
        enc({ type: "CUSTOM", name: "metrics", value: { latency_ms: 1840, passages_used: citations.length } })
      );
      controller.enqueue(enc({ type: "RUN_FINISHED" }));
      controller.close();
    },
  });
}
