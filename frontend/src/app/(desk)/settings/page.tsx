"use client";

import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";

type Settings = {
  trading_mode: string;
  live_trading_enabled: boolean;
  live_activation: string;
  emergency_stop: boolean;
  risk_profile: string;
  trading_interval_seconds: number;
  max_capital_allocation_pct: string;
  max_daily_loss_pct: string;
  max_drawdown_pct: string;
  max_position_allocation_pct: string;
  stop_loss_pct: string;
  take_profit_pct: string;
  token_whitelist: string[];
  gemini_model: string;
  gemini_models: { id: string; label: string }[];
  strategies: { strategy_key: string; display_name: string; enabled: boolean }[];
  portfolio_uuid: string | null;
  portfolio_name: string | null;
};

const PROFILES: Record<string, Pick<Settings, "max_position_allocation_pct" | "stop_loss_pct" | "take_profit_pct" | "max_daily_loss_pct" | "max_drawdown_pct">> = {
  conservative: {
    max_position_allocation_pct: "10",
    stop_loss_pct: "3",
    take_profit_pct: "5",
    max_daily_loss_pct: "3",
    max_drawdown_pct: "10",
  },
  balanced: {
    max_position_allocation_pct: "25",
    stop_loss_pct: "5",
    take_profit_pct: "10",
    max_daily_loss_pct: "5",
    max_drawdown_pct: "15",
  },
  aggressive: {
    max_position_allocation_pct: "50",
    stop_loss_pct: "8",
    take_profit_pct: "15",
    max_daily_loss_pct: "10",
    max_drawdown_pct: "25",
  },
};

type Portfolios = {
  data_source: string;
  is_mock: boolean;
  warning: string | null;
  selected_portfolio_uuid: string | null;
  portfolios: { uuid: string; name: string; type: string }[];
};

export default function SettingsPage() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [portfolios, setPortfolios] = useState<Portfolios | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [selected, setSelected] = useState("");

  async function load() {
    const [nextSettings, nextPortfolios] = await Promise.all([
      api<Settings>("/api/settings"),
      api<Portfolios>("/api/portfolios"),
    ]);
    setSettings(nextSettings);
    setPortfolios(nextPortfolios);
    setSelected(nextPortfolios.selected_portfolio_uuid || "");
  }

  useEffect(() => {
    load().catch((err: Error) => setError(err.message));
  }, []);

  async function save() {
    if (!settings) return;
    setError("");
    setMessage("");
    try {
      const updated = await api<Settings>("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          risk_profile: settings.risk_profile,
          trading_interval_seconds: Number(settings.trading_interval_seconds),
          emergency_stop: settings.emergency_stop,
          max_capital_allocation_pct: settings.max_capital_allocation_pct,
          max_daily_loss_pct: settings.max_daily_loss_pct,
          max_drawdown_pct: settings.max_drawdown_pct,
          max_position_allocation_pct: settings.max_position_allocation_pct,
          stop_loss_pct: settings.stop_loss_pct,
          take_profit_pct: settings.take_profit_pct,
          token_whitelist: settings.token_whitelist,
          gemini_model: settings.gemini_model,
          strategies: Object.fromEntries(settings.strategies.map((item) => [item.strategy_key, item.enabled])),
        }),
      });
      setSettings(updated);
      setMessage("Settings saved. No orders were sent.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    }
  }

  async function choosePortfolio() {
    setError("");
    setMessage("");
    try {
      await api("/api/portfolios/select", {
        method: "POST",
        body: JSON.stringify({ portfolio_uuid: selected }),
      });
      setMessage("Portfolio selected. Sync to read its balances.");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Selection failed");
    }
  }

  async function sync() {
    setError("");
    setMessage("");
    try {
      const result = await api<{ warnings: string[]; books_reconciled: boolean }>("/api/portfolio/sync", {
        method: "POST",
      });
      setMessage(
        result.books_reconciled
          ? "Read-only sync completed and quantities reconciled."
          : "Sync stored a snapshot. Quantities did not reconcile.",
      );
      if (result.warnings.length) setError(result.warnings.join(" "));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sync failed");
    }
  }

  if (!settings || !portfolios) {
    return error ? <p className="text-sm text-rose-300">{error}</p> : <p className="text-sm text-zinc-500">Loading settings…</p>;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold">Settings</h1>
        <Badge className="text-solana-purple">{settings.trading_mode}</Badge>
        {portfolios.is_mock ? <Badge className="text-amber-200">Mock venue</Badge> : <Badge className="text-solana-green">Coinbase</Badge>}
      </div>
      {message ? <p className="text-sm text-solana-green">{message}</p> : null}
      {error ? <p className="text-sm text-rose-300">{error}</p> : null}
      {portfolios.warning ? <p className="text-sm text-amber-200">{portfolios.warning}</p> : null}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Operating mode</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <label className="flex items-center gap-2">
              <input type="radio" checked={settings.trading_mode !== "live"} readOnly /> Paper trading
            </label>
            <label className="flex items-center gap-2">
              <input type="radio" checked={settings.trading_mode === "live" && settings.live_trading_enabled} readOnly /> Live trading
            </label>
            <p className="text-xs text-zinc-500">{settings.live_activation}</p>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={settings.emergency_stop}
                onChange={(event) => setSettings({ ...settings, emergency_stop: event.target.checked })}
              />
              Emergency stop
            </label>
            <p className="text-xs text-zinc-500">The flag is saved. The worker reads it and skips the cycle.</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Portfolio</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {portfolios.portfolios.map((portfolio) => (
              <label key={portfolio.uuid} className="flex items-center gap-2">
                <input
                  type="radio"
                  name="portfolio"
                  checked={selected === portfolio.uuid}
                  onChange={() => setSelected(portfolio.uuid)}
                />
                <span>
                  {portfolio.name}
                  <span className="ml-2 text-xs text-zinc-500">{portfolio.type}</span>
                </span>
              </label>
            ))}
            <div className="flex gap-2">
              <Button type="button" onClick={choosePortfolio} disabled={!selected}>
                Use portfolio
              </Button>
              <Button type="button" variant="outline" onClick={sync}>
                Sync balances
              </Button>
            </div>
            <p className="text-xs text-zinc-500">
              Selected: {settings.portfolio_name || "none"}. Sync is read-only and does not change the paper book.
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Risk</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2">
            <Field label="Profile">
              <select
                className="h-9 w-full rounded-md border border-white/10 bg-black/40 px-2 text-sm"
                value={settings.risk_profile}
                onChange={(event) => {
                  const risk_profile = event.target.value;
                  setSettings({ ...settings, risk_profile, ...PROFILES[risk_profile] });
                }}
              >
                <option value="conservative">Conservative</option>
                <option value="balanced">Balanced</option>
                <option value="aggressive">Aggressive</option>
              </select>
            </Field>
            <NumberField label="Interval (seconds)" value={String(settings.trading_interval_seconds)} onChange={(value) => setSettings({ ...settings, trading_interval_seconds: Number(value) })} />
            <NumberField label="Max capital %" value={settings.max_capital_allocation_pct} onChange={(value) => setSettings({ ...settings, max_capital_allocation_pct: value })} />
            <NumberField label="Position size %" value={settings.max_position_allocation_pct} onChange={(value) => setSettings({ ...settings, max_position_allocation_pct: value })} />
            <NumberField label="Daily loss %" value={settings.max_daily_loss_pct} onChange={(value) => setSettings({ ...settings, max_daily_loss_pct: value })} />
            <NumberField label="Drawdown %" value={settings.max_drawdown_pct} onChange={(value) => setSettings({ ...settings, max_drawdown_pct: value })} />
            <NumberField label="Stop-loss %" value={settings.stop_loss_pct} onChange={(value) => setSettings({ ...settings, stop_loss_pct: value })} />
            <NumberField label="Take-profit %" value={settings.take_profit_pct} onChange={(value) => setSettings({ ...settings, take_profit_pct: value })} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Strategies and whitelist</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {settings.strategies.map((strategy) => (
              <label key={strategy.strategy_key} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={strategy.enabled}
                  onChange={(event) =>
                    setSettings({
                      ...settings,
                      strategies: settings.strategies.map((item) =>
                        item.strategy_key === strategy.strategy_key ? { ...item, enabled: event.target.checked } : item,
                      ),
                    })
                  }
                />
                {strategy.display_name}
                {strategy.strategy_key === "ai_assisted" ? (
                  <span className="text-xs text-zinc-500">Gemini and Grok advise. They do not send a Coinbase order.</span>
                ) : null}
              </label>
            ))}
            <Field label="Gemini model">
              <select
                className="h-9 w-full rounded-md border border-white/10 bg-black/40 px-2 text-sm"
                value={settings.gemini_model}
                onChange={(event) => setSettings({ ...settings, gemini_model: event.target.value })}
              >
                {(settings.gemini_models || []).map((model) => (
                  <option key={model.id} value={model.id}>
                    {model.label}
                  </option>
                ))}
              </select>
            </Field>
            <label className="block text-xs text-zinc-400">
              Token whitelist
              <textarea
                className="mt-1 h-24 w-full rounded-md border border-white/10 bg-black/40 p-2 text-sm"
                value={settings.token_whitelist.join(", ")}
                onChange={(event) =>
                  setSettings({
                    ...settings,
                    token_whitelist: event.target.value.split(",").map((item) => item.trim().toUpperCase()).filter(Boolean),
                  })
                }
              />
            </label>
          </CardContent>
        </Card>
      </div>
      <Button type="button" onClick={save}>
        Save settings
      </Button>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-xs text-zinc-400">
      {label}
      <div className="mt-1">{children}</div>
    </label>
  );
}

function NumberField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <Field label={label}>
      <Input value={value} onChange={(event) => onChange(event.target.value)} />
    </Field>
  );
}
