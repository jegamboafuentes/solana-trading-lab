"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { AuthorCredit, BrandMark, LabMark } from "@/components/brand";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { TOKEN_KEY } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError("");
    try {
      const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const response = await fetch(`${base}/api/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        setError(body?.error?.message || "Sign-in failed");
        return;
      }
      sessionStorage.setItem(TOKEN_KEY, body.token);
      router.replace("/");
    } catch {
      setError("The API is not reachable.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <form onSubmit={onSubmit} className="w-full max-w-sm rounded-xl border border-white/10 bg-zinc-950/80 p-6">
        <div className="mb-4">
          <BrandMark />
        </div>
        <div className="mb-4 flex justify-center">
          <LabMark className="h-28 w-28" />
        </div>
        <div className="mb-1 text-center text-xs uppercase tracking-[0.18em] text-solana-green">Paper trading</div>
        <h1 className="text-center text-xl font-semibold">Solana Trading Lab</h1>
        <p className="mb-6 mt-2 text-center text-sm text-zinc-400">
          Administrator sign-in. This password is not a Coinbase credential, and this screen cannot place an order.
        </p>
        <label className="mb-2 block text-xs text-zinc-400" htmlFor="password">
          Password
        </label>
        <Input
          id="password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        {error ? <p className="mt-3 text-sm text-rose-300">{error}</p> : null}
        <Button className="mt-4 w-full" disabled={pending || password.length === 0}>
          {pending ? "Signing in…" : "Sign in"}
        </Button>
        <div className="mt-4">
          <AuthorCredit />
        </div>
      </form>
    </div>
  );
}
