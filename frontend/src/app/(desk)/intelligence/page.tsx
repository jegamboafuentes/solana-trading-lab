"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { usd, when } from "@/lib/format";

type Row = {
  asset: string;
  rules: { strategy_key: string; signal: string; reason: string; created_at: string }[];
  model: null | {
    signal: string;
    confidence: string | null;
    sentiment: string | null;
    reasoning: string;
    risks: string[];
    risk_engine_decision: string | null;
    model: string | null;
    created_at: string;
  };
};

type Payload = {
  enabled: boolean;
  configured: boolean;
  model: string | null;
  ai_cost: string | null;
  note: string;
  rows: Row[];
};

export default function IntelligencePage() {
  const [data, setData] = useState<Payload | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  function load() {
    return api<Payload>("/api/intelligence")
      .then(setData)
      .catch((err: Error) => setError(err.message));
  }

  useEffect(() => {
    void load();
  }, []);

  async function run() {
    setBusy(true);
    setError("");
    try {
      const body = await api<{ intelligence: Payload }>("/api/intelligence/run", { method: "POST" });
      setData(body.intelligence);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The model review failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">AI intelligence</h1>
          <p className="mt-1 max-w-2xl text-sm text-zinc-400">
            Gemini can recommend BUY, SELL, or HOLD. On the live book that review is stored and is not sent to Coinbase.
            Grok will sit beside it, and an order is considered only when both agree.
          </p>
        </div>
        <Button onClick={() => void run()} disabled={busy || !data?.configured || !data.enabled}>
          {busy ? "Asking…" : "Ask the model"}
        </Button>
      </div>
      {error ? <p className="text-sm text-rose-300">{error}</p> : null}
      {data ? (
        <Card>
          <CardHeader>
            <CardTitle>{data.configured ? data.model : "Model off"}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm text-zinc-300">
            <p>Recorded token cost {usd(data.ai_cost)}. That cost is stored on the paper book and is not a Coinbase fee.</p>
            <p className="text-zinc-500">{data.note}</p>
          </CardContent>
        </Card>
      ) : (
        <p className="text-sm text-zinc-500">Loading the model view…</p>
      )}
      {data?.rows.map((row) => (
        <Card key={row.asset}>
          <CardHeader>
            <CardTitle>{row.asset}</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 md:grid-cols-2">
            <div>
              <p className="mb-2 text-xs uppercase tracking-wide text-zinc-500">Rules</p>
              {row.rules.length === 0 ? (
                <p className="text-sm text-zinc-500">No rule signal yet.</p>
              ) : (
                row.rules.map((rule) => (
                  <p key={rule.strategy_key} className="text-sm">
                    <span className="text-zinc-400">{rule.strategy_key}</span> {rule.signal}
                    <span className="block text-xs text-zinc-500">{rule.reason}</span>
                  </p>
                ))
              )}
            </div>
            <div>
              <p className="mb-2 text-xs uppercase tracking-wide text-zinc-500">Model</p>
              {row.model ? (
                <div className="space-y-1 text-sm">
                  <p>
                    {row.model.signal}
                    {row.model.confidence ? ` · confidence ${row.model.confidence}` : ""}
                    {row.model.sentiment ? ` · ${row.model.sentiment}` : ""}
                  </p>
                  <p className="text-zinc-400">{row.model.reasoning}</p>
                  {row.model.risks.length > 0 ? (
                    <p className="text-xs text-zinc-500">Risks: {row.model.risks.join("; ")}</p>
                  ) : null}
                  <p className="text-xs text-zinc-500">
                    Risk engine {row.model.risk_engine_decision || "pending"} · {when(row.model.created_at)}
                  </p>
                </div>
              ) : (
                <p className="text-sm text-zinc-500">No model review yet.</p>
              )}
            </div>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
