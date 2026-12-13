import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { FooterSection } from "@/components/landing/footer-section";
import { Navigation } from "@/components/landing/navigation";
import { CHECKED, TOOLS } from "../tools";

const REPO = "https://github.com/Ary0520/Leaka-AI";

export const dynamicParams = false;
export const generateStaticParams = () => TOOLS.map((t) => ({ tool: t.slug }));

export function generateMetadata({ params }: { params: { tool: string } }): Metadata {
  const t = TOOLS.find((x) => x.slug === params.tool);
  if (!t) return {};
  const title = t.closed ? `${t.name} alternative: open source and self-hosted` : `Open-source ${t.name} alternative`;
  return {
    title,
    description: t.intro,
    alternates: { canonical: `/alternatives/${t.slug}` },
    openGraph: { title, description: t.intro, url: `/alternatives/${t.slug}`, type: "website", images: ["/og-image.png"] },
  };
}

const OURS = [
  "Tests in plain English, with screenshots of every step",
  "A map of your app that shows which parts have no test",
  "Failures sent to Slack, Jira, Linear or email, and a status on your GitHub commits",
  "Your own model key: OpenAI, Anthropic, OpenRouter, or a local model through Ollama",
  "No seats, no test limits, no contract. The code is AGPL-3.0",
];

const LIMITS = [
  "It's young. The current version is alpha, and one person maintains it.",
  "Web apps only. No native mobile or desktop.",
  "You host it, and you pay your model provider. Our own test runs cost about 2 to 5 US cents each on small models.",
  "No SOC 2 or other certification, and no support contract.",
];

const List = ({ items }: { items: string[] }) => (
  <ul className="space-y-3">
    {items.map((i) => (
      <li key={i} className="border-t border-foreground/15 pt-3">{i}</li>
    ))}
  </ul>
);

export default function ToolPage({ params }: { params: { tool: string } }) {
  const t = TOOLS.find((x) => x.slug === params.tool);
  if (!t) notFound();
  return (
    <main className="min-h-screen">
      <Navigation />
      <article className="max-w-[1100px] mx-auto px-6 lg:px-12 pt-36 pb-24">
        <h1 className="text-5xl lg:text-7xl font-display tracking-tight mb-6 max-w-4xl">{t.headline}</h1>
        <p className="text-xl text-muted-foreground max-w-2xl mb-8">{t.intro}</p>
        <div className="flex flex-wrap gap-4 mb-12">
          <a href={REPO} className="px-7 py-4 rounded-full bg-foreground text-background font-medium hover:bg-foreground/90">Get Leaka on GitHub</a>
          <a href={`${REPO}#run-it-yourself`} className="px-7 py-4 rounded-full border border-foreground/30 hover:bg-foreground/5">How to run it</a>
        </div>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/dashboard.png" alt="Leaka's map of an app, warning that the login page is high risk and has no test" width={1440} height={900} className="w-full h-auto rounded-xl border border-foreground/15 mb-16" />

        <section className="mb-16 max-w-3xl">
          <h2 className="text-3xl font-display mb-5">{t.closed ? "What happened" : `What ${t.name} costs`}</h2>
          {t.price.map((p) => (
            <p key={p.url} className="text-lg mb-3">
              {p.text}{" "}
              <a href={p.url} rel="nofollow noopener" className="text-muted-foreground underline underline-offset-4">{p.source}</a>
            </p>
          ))}
          {!t.closed && <p className="text-lg">Leaka is free to download and run. You pay for your own model usage and the computer it runs on.</p>}
        </section>

        <div className="grid md:grid-cols-2 gap-12 lg:gap-20 mb-16">
          <section>
            <h2 className="text-3xl font-display mb-5">What you get with Leaka</h2>
            <List items={OURS} />
          </section>
          <section>
            <h2 className="text-3xl font-display mb-5">What to know first</h2>
            <List items={LIMITS} />
          </section>
        </div>

        {t.theirs.length > 0 && (
          <section className="mb-16 max-w-3xl">
            <h2 className="text-3xl font-display mb-5">When {t.name} is the better choice</h2>
            <List items={t.theirs} />
          </section>
        )}

        <nav className="border-t border-foreground/15 pt-8">
          <h2 className="text-lg mb-3">Compare with another tool</h2>
          <div className="flex flex-wrap gap-x-6 gap-y-2">
            {TOOLS.filter((x) => x !== t).map((x) => (
              <Link key={x.slug} href={`/alternatives/${x.slug}`} className="underline underline-offset-4 text-muted-foreground hover:text-foreground">{x.name}</Link>
            ))}
          </div>
        </nav>
        <p className="text-sm text-muted-foreground mt-10">
          Prices and facts checked on {CHECKED} from the linked public pages. {t.name} is a trademark of its owner, and Leaka isn&apos;t affiliated with it. Spotted a mistake?{" "}
          <a href={`${REPO}/issues`} className="underline underline-offset-4">Tell us</a> and we&apos;ll fix it.
        </p>
      </article>
      <FooterSection />
    </main>
  );
}
