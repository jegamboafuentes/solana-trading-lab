"use client";

import { useEffect, useState } from "react";
import { Line, LineChart, ResponsiveContainer, Tooltip, YAxis } from "recharts";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { percent, precise, usd, when } from "@/lib/format";

type Overview = {
  mode: string;
  live_trading_enabled: boolean;
  bot_status: string;
  emergency_stop: boolean;
  data_source: string;
  execution: { enabled: boolean; reason: string; reconciliation_ok: boolean | null };
  worker?: { scheduler_enabled: boolean; interval_seconds: number; status: string };
  portfolio: { uuid: string | null; name: string | null };
  paper: {
    total_value: string | null;
    starting_capital: string | null;
    starting_sol: string | null;
    available_cash: string | null;
    invested_capital: string | null;
    unrealized_pnl: string | null;
    realized_pnl: string | null;
    fees: string | null;
    infrastructure_cost: string | null;
    ai_cost: string | null;
    net_return_pct: string | null;
    daily_performance_pct: string | null;
    max_drawdown_pct: string | null;
    balances: { asset: string; quantity: string; price: string | null; market_value: string | null; is_cash: boolean }[];
  };
  exchange_snapshot: null | {
    portfolio_name: string | null;
    total_value: string | null;
    books_reconciled: boolean | null;
    float_fields_used: boolean;
    usdc_peg_assumed: boolean;
    is_mock: boolean;
    observed_at: string | null;
    balances: { asset: string; quantity: string; market_value: string | null; is_cash: boolean }[];
  };
  equity_curve: { observed_at: string; total_value: string }[];
  last_sync_at: string | null;
  last_mark_at: string | null;
  last_cycle_at: string | null;
  recent_risk_events: { severity: string; code: string; message: string; created_at: string }[];
  notes: string[];
};

export default function OverviewPage() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Overview>("/api/overview")
      .then(setData)
      .catch((err: Error) => setError(err.message));
  }, []);

  if (error) return <p className="text-sm text-rose-300">{error}</p>;
  if (!data) return <p className="text-sm text-zinc-500">Loading the book…</p>;

  const curve = data.equity_curve.map((point) => ({
    time: point.observed_at,
    total: Number(point.total_value),
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-2 text-2xl font-semibold">Overview</h1>
        <Badge className="border-solana-purple/40 text-solana-purple">{data.mode}</Badge>
        <Badge className={data.data_source === "mock" ? "text-amber-200" : "text-solana-green"}>
          {data.mode === "live" ? "Coinbase live" : data.data_source === "mock" ? "Mock data" : "Coinbase read"}
        </Badge>
        <Badge className="text-zinc-300">Bot {data.bot_status}</Badge>
        {data.emergency_stop ? <Badge className="text-rose-300">Emergency stop</Badge> : null}
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Metric label="Portfolio value" value={usd(data.paper.total_value)} detail={`Exact ${precise(data.paper.total_value)}`} />
        <Metric label="Starting capital" value={usd(data.paper.starting_capital)} detail={`${precise(data.paper.starting_sol)} SOL`} />
        <Metric label="Available cash" value={usd(data.paper.available_cash)} />
        <Metric label="Invested capital" value={usd(data.paper.invested_capital)} />
        <Metric label="Unrealized P&L" value={usd(data.paper.unrealized_pnl)} />
        <Metric label="Realized P&L" value={usd(data.paper.realized_pnl)} />
        <Metric label="Trading fees" value={usd(data.paper.fees)} />
        <Metric label="Net return" value={percent(data.paper.net_return_pct)} />
        <Metric label="Daily performance" value={percent(data.paper.daily_performance_pct)} detail="Needs 24h of marks" />
        <Metric label="Max drawdown" value={percent(data.paper.max_drawdown_pct)} />
        <Metric label="Infrastructure cost" value={usd(data.paper.infrastructure_cost)} detail="Not subtracted yet" />
        <Metric label="AI cost" value={usd(data.paper.ai_cost)} detail="Not subtracted yet" />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Paper equity</CardTitle>
          </CardHeader>
          <CardContent className="h-72">
            {curve.length === 0 ? (
              <p className="text-sm text-zinc-500">No mark yet.</p>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={curve}>
                  <YAxis stroke="#71717a" tick={{ fontSize: 12 }} width={72} domain={["auto", "auto"]} />
                  <Tooltip
                    contentStyle={{ background: "#09090b", border: "1px solid rgba(255,255,255,0.1)" }}
                    formatter={(value) => usd(String(value ?? ""))}
                  />
                  <Line type="monotone" dataKey="total" stroke="#14F195" strokeWidth={2} dot={{ r: 3 }} />
                </LineChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Cycle</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <Row
              label="Worker"
              value={data.worker?.scheduler_enabled ? `Every ${data.worker.interval_seconds}s` : "Not started"}
            />
            <Row label="Last cycle" value={data.last_cycle_at ? when(data.last_cycle_at) : "No cycle has run"} />
            <Row label="Last mark" value={when(data.last_mark_at)} />
            <Row label="Last exchange sync" value={when(data.last_sync_at)} />
            <Row label="Execution" value={data.execution.enabled ? "On" : "Off"} />
            <p className="text-xs text-zinc-500">{data.execution.reason}</p>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Paper balances</CardTitle>
          </CardHeader>
          <CardContent>
            <BalanceTable rows={data.paper.balances} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Exchange snapshot</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {data.exchange_snapshot ? (
              <>
                <Row label="Portfolio" value={data.exchange_snapshot.portfolio_name || "—"} />
                <Row label="Marked value" value={usd(data.exchange_snapshot.total_value)} />
                <Row
                  label="Reconciled"
                  value={data.exchange_snapshot.books_reconciled ? "Yes" : "No"}
                />
                {data.exchange_snapshot.float_fields_used ? (
                  <p className="text-xs text-amber-200">Coinbase returned some quantities as JSON numbers.</p>
                ) : null}
                {data.exchange_snapshot.usdc_peg_assumed ? (
                  <p className="text-xs text-amber-200">USDC is marked at 1 USD because no USDC-USD price was stored.</p>
                ) : null}
                <BalanceTable rows={data.exchange_snapshot.balances} />
              </>
            ) : (
              <p className="text-sm text-zinc-400">
                No exchange snapshot yet. Select a portfolio in Settings and sync. That read does not replace the paper book.
              </p>
            )}
          </CardContent>
        </Card>
      </div>

      {data.recent_risk_events.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle>Recent risk events</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {data.recent_risk_events.map((event) => (
              <div key={`${event.code}-${event.created_at}`} className="text-sm">
                <span className="text-zinc-500">{when(event.created_at)}</span>{" "}
                <span className="text-amber-200">{event.code}</span> — {event.message}
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      <ul className="space-y-1 text-xs text-zinc-500">
        {data.notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
    </div>
  );
}

function Metric({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{label}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="font-mono text-xl">{value}</div>
        {detail ? <div className="mt-1 text-xs text-zinc-500">{detail}</div> : null}
      </CardContent>
    </Card>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <span className="text-zinc-500">{label}</span>
      <span className="text-right">{value}</span>
    </div>
  );
}

function BalanceTable({
  rows,
}: {
  rows: { asset: string; quantity: string; market_value?: string | null; price?: string | null; is_cash: boolean }[];
}) {
  if (rows.length === 0) return <p className="text-sm text-zinc-500">No balances.</p>;
  return (
    <table className="w-full text-left text-sm">
      <thead className="text-xs uppercase text-zinc-500">
        <tr>
          <th className="py-1">Asset</th>
          <th>Quantity</th>
          <th>Value</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.asset} className="border-t border-white/5">
            <td className="py-1.5">{row.asset}</td>
            <td className="font-mono">{precise(row.quantity)}</td>
            <td className="font-mono">{usd(row.market_value)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
