"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Activity, History, LayoutDashboard, LineChart, Menu, Radar, Settings, Sparkles, X } from "lucide-react";
import { AuthorCredit, BrandMark, LabMark } from "@/components/brand";
import { TOKEN_KEY } from "@/lib/api";
import { cn } from "@/lib/utils";

const links = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/scanner", label: "Scanner", icon: Radar },
  { href: "/positions", label: "Positions", icon: Activity },
  { href: "/history", label: "History", icon: History },
  { href: "/backtest", label: "Backtest", icon: LineChart },
  { href: "/intelligence", label: "Intelligence", icon: Sparkles },
  { href: "/settings", label: "Settings", icon: Settings },
];

function NavLinks({ pathname, onNavigate }: { pathname: string; onNavigate?: () => void }) {
  return (
    <nav className="space-y-1">
      {links.map((link) => {
        const active = pathname === link.href;
        const Icon = link.icon;
        return (
          <Link
            key={link.href}
            href={link.href}
            onClick={onNavigate}
            className={cn(
              "flex items-center gap-3 rounded-md px-2 py-3 text-base text-zinc-300 hover:bg-white/5 hover:text-white md:py-2 md:text-sm",
              active && "bg-white/10 text-white",
            )}
          >
            <Icon className="h-5 w-5 md:h-4 md:w-4" />
            {link.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    setMenuOpen(false);
  }, [pathname]);

  return (
    <div className="relative flex min-h-screen">
      <aside className="relative hidden w-60 shrink-0 border-r border-white/10 bg-black/40 p-4 md:block">
        <div className="mb-8 flex items-center gap-3 px-2">
          <LabMark />
          <div>
            <div className="text-sm font-semibold">Solana Trading Lab</div>
            <div className="text-[11px] text-zinc-500">Paper desk</div>
          </div>
        </div>
        <NavLinks pathname={pathname} />
        <div className="absolute bottom-4 left-4 right-4 space-y-2">
          <BrandMark />
          <AuthorCredit />
        </div>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="border-b border-white/10 px-4 py-3 md:px-8">
          <div className="flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-md border border-white/10 text-zinc-200 md:hidden"
                aria-expanded={menuOpen}
                aria-controls="mobile-nav"
                onClick={() => setMenuOpen((open) => !open)}
              >
                {menuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
                <span className="sr-only">{menuOpen ? "Close menu" : "Open menu"}</span>
              </button>
              <LabMark className="h-9 w-9 md:hidden" />
              <div className="min-w-0">
                <div className="truncate text-sm font-semibold md:hidden">Solana Trading Lab</div>
                <div className="truncate text-[11px] uppercase tracking-[0.18em] text-zinc-500">Experimental spot book</div>
              </div>
            </div>
            <button
              className="shrink-0 text-xs text-zinc-400 hover:text-white"
              onClick={() => {
                sessionStorage.removeItem(TOKEN_KEY);
                router.replace("/login");
              }}
            >
              Sign out
            </button>
          </div>
          {menuOpen ? (
            <div id="mobile-nav" className="mt-3 border-t border-white/10 pt-3 md:hidden">
              <NavLinks pathname={pathname} onNavigate={() => setMenuOpen(false)} />
              <div className="space-y-2 px-2 pt-4">
                <BrandMark />
                <AuthorCredit />
              </div>
            </div>
          ) : null}
        </header>
        <main className="px-4 py-6 md:px-8">{children}</main>
      </div>
    </div>
  );
}
