import type { Metadata } from "next";
import Link from "next/link";
import { FooterSection } from "@/components/landing/footer-section";
import { Navigation } from "@/components/landing/navigation";
import { TOOLS } from "./tools";

const title = "Open-source alternatives to paid AI testing tools";
const description = "How Leaka, a free and open-source AI QA platform, compares with testRigor, mabl, QA Wolf, Rainforest QA and Momentic, and what to use now that Octomind and Bugster have closed.";
export const metadata: Metadata = {
  title,
  description,
  alternates: { canonical: "/alternatives" },
  openGraph: { title, description, url: "/alternatives", type: "website", images: ["/share.png"] },
};

export default function AlternativesPage() {
  return (
    <main className="min-h-screen">
      <Navigation />
      <div className="max-w-[1100px] mx-auto px-6 lg:px-12 pt-36 pb-24">
        <h1 className="text-5xl lg:text-7xl font-display tracking-tight mb-6">Paid AI testing tools, and an open-source one</h1>
        <p className="text-xl text-muted-foreground max-w-2xl mb-16">
          Pick the tool you use or were about to buy. Every page says what it costs, where it beats Leaka and where it doesn&apos;t.
        </p>
        <ul className="border-t border-foreground/15">
          {TOOLS.map((t) => (
            <li key={t.slug} className="border-b border-foreground/15">
              <Link href={`/alternatives/${t.slug}`} className="grid md:grid-cols-[260px_1fr] gap-2 md:gap-8 py-7 group">
                <span className="text-2xl font-display group-hover:underline underline-offset-4">{t.name}</span>
                <span className="text-muted-foreground">{t.intro}</span>
              </Link>
            </li>
          ))}
        </ul>
      </div>
      <FooterSection />
    </main>
  );
}
