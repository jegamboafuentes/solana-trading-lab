"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { precise, when } from "@/lib/format";

type Position = {
  product_id: string;
  asset: string;
  strategy_key: string;
  quantity: string;
  entry_price: string;
  stop_loss_price: string | null;
  take_profit_price: string | null;
  opened_at: string;
};

type Cycle = {
  halted: string | null;
  note: string;
  signals: { product_id: string; strategy_key: string; signal: string; reason: string; accepted_by_risk: boolean | null }[];
  fills: { product_id: string; side: string; quantity: string; price: string; strategy_key: string; partial: boolean }[];
};

export default function PositionsPage() {
  const [positions, setPositions] = useState<Position[] | null>(null);
  const [cycle, setCycle] = useState<Cycle | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  function load() {
    return api<{ positions: Position[] }>("/api/positions").then((body) => setPositions(body.positions));
  }

  useEffect(() => {
    load().catch((err: Error) => setError(err.message));
  }, []);

  async function runCycle() {
    setPending(true);
    setError("");
    try {
      const result = await api<Cycle>("/api/paper/cycle", { method: "POST" });
      setCycle(result);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Paper cycle failed");
    } finally {
      setPending(false);
    }
  }

  if (error && !positions) return <p className="text-sm text-rose-300">{error}</p>;
  if (!positions) return <p className="text-sm text-zinc-500">Loading positions…</p>;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold">Active positions</h1>
        <Button className="ml-auto" size="sm" onClick={runCycle} disabled={pending}>
          {pending ? "Running…" : "Run paper cycle"}
        </Button>
      </div>
      <p className="max-w-3xl text-sm text-zinc-400">
        Paper fills stay in this lab. A stop or target is an instruction, and the fill can be worse after the spread and
        slippage. Coinbase is not sent an order.
      </p>
      {error ? <p className="text-sm text-rose-300">{error}</p> : null}
      {cycle?.halted ? <p className="text-sm text-amber-200">Cycle halted: {cycle.halted}</p> : null}
      {positions.length === 0 ? (
        <p className="text-sm text-zinc-500">No open paper positions.</p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-white/10">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="bg-black/40 text-xs uppercase tracking-wide text-zinc-500">
              <tr>
                <th className="px-3 py-2">Token</th>
                <th className="px-3 py-2">Strategy</th>
                <th className="px-3 py-2">Quantity</th>
                <th className="px-3 py-2">Entry</th>
                <th className="px-3 py-2">Stop</th>
                <th className="px-3 py-2">Target</th>
                <th className="px-3 py-2">Opened</th>
              </tr>
            </thead>
            <tbody>
              {positions.map((position) => (
                <tr key={`${position.strategy_key}-${position.product_id}`} className="border-t border-white/5">
                  <td className="px-3 py-2 font-medium">{position.asset}</td>
                  <td className="px-3 py-2">{position.strategy_key}</td>
                  <td className="px-3 py-2 font-mono">{precise(position.quantity)}</td>
                  <td className="px-3 py-2 font-mono">{precise(position.entry_price)}</td>
                  <td className="px-3 py-2 font-mono">{precise(position.stop_loss_price)}</td>
                  <td className="px-3 py-2 font-mono">{precise(position.take_profit_price)}</td>
                  <td className="px-3 py-2 text-zinc-400">{when(position.opened_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {cycle && cycle.fills.length > 0 ? (
        <p className="text-sm text-zinc-300">
          {cycle.fills.length} paper fill{cycle.fills.length === 1 ? "" : "s"} this cycle.
        </p>
      ) : null}
    </div>
  );
}
