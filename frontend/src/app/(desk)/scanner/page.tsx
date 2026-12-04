"use client";

import { useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { percent, precise, when } from "@/lib/format";

type Row = {
  symbol: string;
  product_id: string | null;
  price: string | null;
  change_24h_pct: string | null;
  volume_24h: string | null;
  spread_bps: string | null;
  eligible: boolean;
  ineligibility_reasons: string[];
  observed_at: string | null;
  is_mock: boolean;
  rsi: string | null;
  momentum: string | null;
  score: string | null;
  signal: string | null;
  status: string;
  rank: number | null;
};

type Payload = { data_source: string; scoring: string; rows: Row[] };
type Key = "rank" | "symbol" | "price" | "change_24h_pct" | "volume_24h" | "rsi" | "momentum" | "score";

const STATUS_LABEL: Record<string, string> = {
  scored: "Scored",
  ineligible: "Ineligible",
  stale: "Stale",
  wide_spread: "Wide spread",
  thin_volume: "Thin volume",
  insufficient_history: "Need more candles",
  not_scored: "Not scored",
};

export default function ScannerPage() {
  const [payload, setPayload] = useState<Payload | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [sortKey, setSortKey] = useState<Key>("rank");
  const [desc, setDesc] = useState(false);

  function load() {
    return api<Payload>("/api/market/products").then(setPayload);
  }

  useEffect(() => {
    load().catch((err: Error) => setError(err.message));
  }, []);

  async function rescore() {
    setPending(true);
    setError("");
    try {
      const next = await api<Payload>("/api/market/scan", { method: "POST" });
      setPayload(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Scan failed");
    } finally {
      setPending(false);
    }
  }

  const rows = useMemo(() => {
    if (!payload) return [];
    const copy = [...payload.rows];
    copy.sort((a, b) => {
      const left = a[sortKey];
      const right = b[sortKey];
      if (sortKey === "symbol") return String(left ?? "").localeCompare(String(right ?? ""));
      const delta = Number(left ?? Infinity) - Number(right ?? Infinity);
      return delta;
    });
    return desc ? copy.reverse() : copy;
  }, [payload, sortKey, desc]);

  function sort(next: Key) {
    if (sortKey === next) setDesc(!desc);
    else {
      setSortKey(next);
      setDesc(next !== "symbol" && next !== "rank");
    }
  }

  if (error && !payload) return <p className="text-sm text-rose-300">{error}</p>;
  if (!payload) return <p className="text-sm text-zinc-500">Loading scanner…</p>;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold">Market scanner</h1>
        {payload.data_source === "mock" ? <Badge className="text-amber-200">Mock data</Badge> : null}
        <Button className="ml-auto" size="sm" onClick={rescore} disabled={pending}>
          {pending ? "Scoring…" : "Score markets"}
        </Button>
      </div>
      <p className="max-w-3xl text-sm text-zinc-400">{payload.scoring}</p>
      {error ? <p className="text-sm text-rose-300">{error}</p> : null}
      <div className="overflow-x-auto rounded-xl border border-white/10">
        <table className="w-full min-w-[980px] text-left text-sm">
          <thead className="bg-black/40 text-xs uppercase tracking-wide text-zinc-500">
            <tr>
              <Th onClick={() => sort("rank")}>Rank</Th>
              <Th onClick={() => sort("symbol")}>Token</Th>
              <Th onClick={() => sort("price")}>Price</Th>
              <Th onClick={() => sort("change_24h_pct")}>24h</Th>
              <Th onClick={() => sort("volume_24h")}>Volume</Th>
              <Th onClick={() => sort("rsi")}>RSI</Th>
              <Th onClick={() => sort("momentum")}>Momentum</Th>
              <Th onClick={() => sort("score")}>Score</Th>
              <th className="px-3 py-2">Signal</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Updated</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.symbol} className="border-t border-white/5">
                <td className="px-3 py-2 font-mono text-zinc-300">{row.rank ?? "—"}</td>
                <td className="px-3 py-2 font-medium">
                  {row.symbol}
                  <div className="text-xs text-zinc-500">{row.product_id || "Not listed"}</div>
                </td>
                <td className="px-3 py-2 font-mono">{precise(row.price)}</td>
                <td className="px-3 py-2 font-mono">{percent(row.change_24h_pct)}</td>
                <td className="px-3 py-2 font-mono">{precise(row.volume_24h)}</td>
                <td className="px-3 py-2 font-mono">{precise(row.rsi)}</td>
                <td className="px-3 py-2 font-mono">{percent(row.momentum)}</td>
                <td className="px-3 py-2 font-mono">{row.score ? Number(row.score).toFixed(1) : "—"}</td>
                <td className="px-3 py-2">{row.signal ? <Signal value={row.signal} /> : <span className="text-zinc-500">—</span>}</td>
                <td className="px-3 py-2">
                  {row.eligible ? (
                    <span className={row.status === "scored" ? "text-solana-green" : "text-amber-200"}>
                      {STATUS_LABEL[row.status] || row.status}
                    </span>
                  ) : (
                    <span className="text-amber-200">{row.ineligibility_reasons.join(", ")}</span>
                  )}
                </td>
                <td className="px-3 py-2 text-zinc-400">{when(row.observed_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Signal({ value }: { value: string }) {
  const tone =
    value === "Very strong" || value === "Strong"
      ? "text-solana-green"
      : value === "Avoid"
        ? "text-rose-300"
        : "text-zinc-200";
  return <span className={tone}>{value}</span>;
}

function Th({ children, onClick }: { children: string; onClick: () => void }) {
  return (
    <th className="px-3 py-2">
      <button className="hover:text-white" onClick={onClick}>
        {children}
      </button>
    </th>
  );
}
