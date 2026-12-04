"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { precise, usd, when } from "@/lib/format";

type Trade = {
  product_id: string;
  side: string;
  quantity: string;
  price: string;
  fee: string;
  realized_pnl: string | null;
  strategy_key: string | null;
  reason: string | null;
  executed_at: string;
};

type Signal = {
  product_id: string;
  strategy_key: string;
  signal: string;
  reason: string;
  accepted_by_risk: boolean | null;
  created_at: string;
};

export default function HistoryPage() {
  const [trades, setTrades] = useState<Trade[] | null>(null);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    api<{ trades: Trade[]; signals: Signal[] }>("/api/paper/history")
      .then((body) => {
        setTrades(body.trades);
        setSignals(body.signals);
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  if (error) return <p className="text-sm text-rose-300">{error}</p>;
  if (!trades) return <p className="text-sm text-zinc-500">Loading history…</p>;

  return (
    <div className="space-y-8">
      <section className="space-y-3">
        <h1 className="text-2xl font-semibold">Trade history</h1>
        <p className="max-w-3xl text-sm text-zinc-400">Paper fills only. These rows were not sent to Coinbase.</p>
        {trades.length === 0 ? (
          <p className="text-sm text-zinc-500">No paper trades yet.</p>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-white/10">
            <table className="w-full min-w-[860px] text-left text-sm">
              <thead className="bg-black/40 text-xs uppercase tracking-wide text-zinc-500">
                <tr>
                  <th className="px-3 py-2">Time</th>
                  <th className="px-3 py-2">Market</th>
                  <th className="px-3 py-2">Side</th>
                  <th className="px-3 py-2">Quantity</th>
                  <th className="px-3 py-2">Price</th>
                  <th className="px-3 py-2">Fee</th>
                  <th className="px-3 py-2">Realized</th>
                  <th className="px-3 py-2">Strategy</th>
                </tr>
              </thead>
              <tbody>
                {trades.map((trade) => (
                  <tr key={`${trade.executed_at}-${trade.product_id}-${trade.side}`} className="border-t border-white/5">
                    <td className="px-3 py-2 text-zinc-400">{when(trade.executed_at)}</td>
                    <td className="px-3 py-2">{trade.product_id}</td>
                    <td className="px-3 py-2">{trade.side}</td>
                    <td className="px-3 py-2 font-mono">{precise(trade.quantity)}</td>
                    <td className="px-3 py-2 font-mono">{precise(trade.price)}</td>
                    <td className="px-3 py-2 font-mono">{usd(trade.fee)}</td>
                    <td className="px-3 py-2 font-mono">{usd(trade.realized_pnl)}</td>
                    <td className="px-3 py-2">{trade.strategy_key}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Recent signals</h2>
        {signals.length === 0 ? (
          <p className="text-sm text-zinc-500">No signals yet. Run a paper cycle from Positions.</p>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-white/10">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="bg-black/40 text-xs uppercase tracking-wide text-zinc-500">
                <tr>
                  <th className="px-3 py-2">Time</th>
                  <th className="px-3 py-2">Market</th>
                  <th className="px-3 py-2">Strategy</th>
                  <th className="px-3 py-2">Signal</th>
                  <th className="px-3 py-2">Risk</th>
                  <th className="px-3 py-2">Reason</th>
                </tr>
              </thead>
              <tbody>
                {signals.map((signal, index) => (
                  <tr key={`${signal.created_at}-${signal.strategy_key}-${index}`} className="border-t border-white/5">
                    <td className="px-3 py-2 text-zinc-400">{when(signal.created_at)}</td>
                    <td className="px-3 py-2">{signal.product_id}</td>
                    <td className="px-3 py-2">{signal.strategy_key}</td>
                    <td className="px-3 py-2">{signal.signal}</td>
                    <td className="px-3 py-2">{signal.accepted_by_risk == null ? "—" : signal.accepted_by_risk ? "Accepted" : "Rejected"}</td>
                    <td className="px-3 py-2 text-zinc-400">{signal.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
