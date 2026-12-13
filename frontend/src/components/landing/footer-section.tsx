"use client";

import { ArrowUpRight } from "lucide-react";
import { AnimatedWave } from "./animated-wave";

const REPO_URL = "https://github.com/Ary0520/Leaka-AI";

const footerLinks: Record<string, { name: string; href: string; badge?: string }[]> = {
  Product: [
    { name: "Features", href: "/#features" },
    { name: "How it works", href: "/#how-it-works" },
    { name: "Pricing", href: "/#pricing" },
    { name: "Integrations", href: "/#integrations" },
  ],
  Compare: [
    { name: "testRigor", href: "/alternatives/testrigor" },
    { name: "mabl", href: "/alternatives/mabl" },
    { name: "QA Wolf", href: "/alternatives/qa-wolf" },
    { name: "All tools", href: "/alternatives" },
  ],
  "Open source": [
    { name: "GitHub", href: REPO_URL },
    { name: "Self-hosting", href: `${REPO_URL}#readme` },
    { name: "License (AGPL-3.0)", href: `${REPO_URL}/blob/main/LICENSE` },
    { name: "Bugs it found", href: "/blog/five-open-source-apps" },
    { name: "Report an issue", href: `${REPO_URL}/issues` },
  ],
  Contact: [
    { name: "Email", href: "mailto:aryansinhag@leaka.live" },
    { name: "Security", href: "/#security" },
  ],
};

const socialLinks = [
  { name: "GitHub", href: REPO_URL },
];

export function FooterSection() {
  return (
    <footer className="relative border-t border-foreground/10">
      {/* Animated wave background */}
      <div className="absolute inset-0 h-64 opacity-20 pointer-events-none overflow-hidden">
        <AnimatedWave />
      </div>
      
      <div className="relative z-10 max-w-[1400px] mx-auto px-6 lg:px-12">
        {/* Main Footer */}
        <div className="py-16 lg:py-24">
          <div className="grid grid-cols-2 md:grid-cols-6 gap-12 lg:gap-8">
            {/* Brand Column */}
            <div className="col-span-2">
              <a href="#" className="inline-flex items-center gap-1 mb-6">
                <img src="/leaka-logo.png" alt="Leaka AI Logo" className="h-10 -mr-1" />
                <span className="text-2xl font-display">Leaka AI</span>
              </a>

              <p className="text-muted-foreground leading-relaxed mb-8 max-w-xs">
                Open-source AI QA agent. Describe a test in plain English; an agent runs it against your app and reports back with screenshots.
              </p>

              {/* Social Links */}
              <div className="flex gap-6">
                {socialLinks.map((link) => (
                  <a
                    key={link.name}
                    href={link.href}
                    className="text-sm text-muted-foreground hover:text-foreground transition-colors flex items-center gap-1 group"
                  >
                    {link.name}
                    <ArrowUpRight className="w-3 h-3 opacity-0 -translate-x-1 group-hover:opacity-100 group-hover:translate-x-0 transition-all" />
                  </a>
                ))}
              </div>
            </div>

            {/* Link Columns */}
            {Object.entries(footerLinks).map(([title, links]) => (
              <div key={title}>
                <h3 className="text-sm font-medium mb-6">{title}</h3>
                <ul className="space-y-4">
                  {links.map((link) => (
                    <li key={link.name}>
                      <a
                        href={link.href}
                        className="text-sm text-muted-foreground hover:text-foreground transition-colors inline-flex items-center gap-2"
                      >
                        {link.name}
                        {"badge" in link && link.badge && (
                          <span className="text-xs px-2 py-0.5 bg-foreground text-background rounded-full">
                            {link.badge}
                          </span>
                        )}
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>

        {/* Bottom Bar */}
        <div className="py-8 border-t border-foreground/10 flex flex-col md:flex-row items-center justify-between gap-4">
          <p className="text-sm text-muted-foreground">
            © 2026 Leaka AI · Open source under AGPL-3.0
          </p>

          <div className="flex items-center gap-4 text-sm text-muted-foreground">
            {/* <span className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-green-500" />
              All systems operational
            </span> */}
          </div>
        </div>
      </div>
    </footer>
  );
}
