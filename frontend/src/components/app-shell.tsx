"use client";

import Link from "next/link";
import { LayoutDashboard, FileText, Sparkles, Layers, History, Webhook, Settings2, LogOut, Compass, ShieldAlert, Activity, Users , Plug} from "lucide-react";
import { cn } from "@/lib/utils";
import { usePathname } from "next/navigation";
import React from "react";
import { useAuth } from "@/app/providers";
import { signOut } from "@/lib/api";
import { getAuthMode } from "@/lib/auth-mode";
import { Button } from "@/components/ui/button";
import { WorkspaceSwitcher } from "@/components/workspace-switcher";

type NavItem = { href: string; label: string; icon: React.ElementType };
type NavGroup = { title: string; items: NavItem[] };

const NAV_GROUPS: NavGroup[] = [
  {
    title: "Overview",
    items: [
      { href: "/dashboard", label: "Analytics & Health", icon: LayoutDashboard },
    ],
  },
  {
    title: "Execution",
    items: [
      { href: "/run-groups", label: "Pipeline Runs", icon: Layers },
      { href: "/runs", label: "All Runs", icon: History },
      { href: "/quarantine", label: "Quarantine", icon: ShieldAlert },
    ],
  },
  {
    title: "Authoring",
    items: [
      { href: "/applications", label: "Applications", icon: Compass },
      { href: "/tests", label: "Test Cases & Suites", icon: FileText },
      { href: "/new", label: "Run a Test", icon: Sparkles },
    ],
  },
  {
    title: "Triage",
    items: [
      { href: "/failures", label: "Failure Analysis", icon: Activity },
    ],
  },
  {
    title: "Management",
    items: [
      { href: "/team", label: "Team & Workspaces", icon: Users },
      { href: "/ci", label: "CI / CD integrations", icon: Webhook },
            { href: "/mcp", label: "IDE Integrations (MCP)", icon: Plug },
      { href: "/settings", label: "Settings", icon: Settings2 },
    ],
  },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user } = useAuth();

  return (
    <div className="flex h-screen overflow-hidden">
      {/* Sidebar */}
      <aside className="hidden md:flex md:w-64 flex-col border-r bg-card/50">
        <div className="px-6 py-5 flex items-center gap-3">
          <div className="w-10 h-10 rounded-lg overflow-hidden bg-transparent grid place-items-center shadow-sm shrink-0">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/leaka-logo.png" alt="Leaka AI" className="w-full h-full object-contain" />
          </div>
          <div className="leading-tight">
            <div className="font-semibold text-sm">Leaka AI</div>
          </div>
        </div>

        <WorkspaceSwitcher />
        <div className="border-b mb-2" />
        <nav className="p-4 space-y-6 flex-1 overflow-y-auto">
          {NAV_GROUPS.map((group) => (
            <div key={group.title}>
              <h4 className="px-2 text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">
                {group.title}
              </h4>
              <div className="space-y-1">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const active =
                    item.href === "/dashboard"
                      ? pathname === "/dashboard"
                      : pathname?.startsWith(item.href);
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                className={cn(
                  "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                  active
                    ? "bg-primary/10 text-primary"
                    : "text-muted-foreground hover:bg-accent hover:text-accent-foreground",
                )}
              >
                <Icon className="w-4 h-4" />
                {item.label}
              </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        {/* User footer */}
        <div className="p-3 border-t space-y-2">
          {user && (
            <div className="px-3 py-2">
              <div className="text-xs font-medium truncate">{user.user_metadata?.full_name || user.email}</div>
              <div className="text-xs text-muted-foreground truncate">{user.email}</div>
            </div>
          )}
          {getAuthMode() !== "local" && (
            <Button
              variant="ghost"
              size="sm"
              className="w-full justify-start gap-2 text-muted-foreground hover:text-destructive"
              onClick={() => signOut()}
            >
              <LogOut className="w-4 h-4" />
              Sign out
            </Button>
          )}
        </div>
      </aside>

      {/* Main */}
      <main className="flex-1 min-w-0 h-full overflow-y-auto">
        <div className="mx-auto max-w-[1400px] px-4 md:px-8 py-6">
          {children}
        </div>
      </main>
    </div>
  );
}
