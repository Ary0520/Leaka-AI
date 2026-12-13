import type { Metadata } from "next";
import { FooterSection } from "@/components/landing/footer-section";
import { Navigation } from "@/components/landing/navigation";

const title = "I let an AI use 5 popular open-source apps. It found real bugs in 4.";
const description = "A recipe app that turns 1 1/2 into 112, a tracker that counts 5 subscriptions as 37, and what the AI got wrong.";
const REPO = "https://github.com/Ary0520/Leaka-AI";

export const metadata: Metadata = {
  title: { absolute: title },
  description,
  alternates: { canonical: "/blog/five-open-source-apps" },
  openGraph: { title, description, url: "/blog/five-open-source-apps", type: "article", publishedTime: "2026-12-13", authors: ["Aryan"], images: ["/share.png"] },
  twitter: { card: "summary_large_image", title, description, images: ["/share.png"] },
};

const A = ({ href, children }: { href: string; children: React.ReactNode }) => (
  <a href={href} className="underline underline-offset-4 decoration-foreground/40 hover:decoration-foreground">{children}</a>
);
const H = ({ children }: { children: React.ReactNode }) => <h2 className="text-3xl font-display tracking-tight pt-8">{children}</h2>;
const Shot = ({ src, alt }: { src: string; alt: string }) => (
  // eslint-disable-next-line @next/next/no-img-element
  <img src={src} alt={alt} width={1280} height={800} className="w-full h-auto rounded-xl border border-foreground/15" />
);
const Code = ({ children }: { children: React.ReactNode }) => <code className="font-mono text-[0.9em] bg-foreground/10 rounded px-1.5 py-0.5">{children}</code>;

export default function Post() {
  return (
    <main className="min-h-screen">
      <Navigation />
      <article className="max-w-[720px] mx-auto px-6 pt-36 pb-24 text-lg leading-relaxed space-y-6">
        <header className="space-y-5">
          <h1 className="text-4xl lg:text-6xl font-display tracking-tight leading-[1.05]">{title}</h1>
          <p className="text-muted-foreground">By Aryan, 13 December 2026. I built the tool, so read this with that in mind.</p>
        </header>

        <p>Type <Code>1 1/2</Code> as an ingredient amount in Mealie, a recipe app with 14,000 GitHub stars. Click away. The box now says <strong>112</strong>.</p>
        <Shot src="/blog/mealie.png" alt="Mealie's recipe editor with an ingredient quantity of 112" />
        <p>I didn&apos;t find that. An AI did, by using the app the way you would.</p>

        <H>Why I tried this</H>
        <p>I had spent months building Leaka, an open-source AI tester for web apps. Then I joined a startup as an intern, where everyone tests by typing one prompt into Claude Code. I thought my project was finished.</p>
        <p>But when you ask a coding agent to test its own work, it already knows what the code is meant to do. I wanted to see what happens when the tester can&apos;t see the code at all. It gets a browser, an address and a short note on what the app is for.</p>
        <p>So I ran it on local copies of five apps I respect. When it thought it had found a bug, a second session had to follow the same steps in a fresh browser. If the bug didn&apos;t show up again, it was thrown away. The Mealie and Wallos bugs were then checked again separately: one on a newer version, one in the source code.</p>

        <H>What it found</H>
        <p><strong>Mealie</strong> joins the digits when you type a mixed fraction, so <Code>1 1/2</Code> becomes 112 with no warning. It shows saved amounts as 1 1/2, so typing it that way is natural. <A href="https://github.com/mealie-recipes/mealie/issues/9458">Reported</A>.</p>
        <p><strong>Wallos</strong>, a subscription tracker, told me I had 37 active subscriptions. I had 5. Its calendar added one for every payment, and one of my subscriptions was billed daily. I sent <A href="https://github.com/ellite/Wallos/pull/1356">a fix</A>.</p>
        <Shot src="/blog/wallos.png" alt="Wallos calendar statistics showing 37 active subscriptions" />
        <p><strong>Vikunja</strong>, a to-do app, understands <Code>Mike 17th</Code> and sets the due date. Type <Code>Mike 17th *shopping</Code> and the date is ignored. Put the label first and it works again. <A href="https://github.com/go-vikunja/vikunja/issues/4687">Reported</A>.</p>
        <p><strong>Memos</strong> won&apos;t save an empty note, but three spaces got past the check. Someone else fixed it within hours of <A href="https://github.com/usememos/memos/issues/6742">the report</A>, and the fix is merged.</p>
        <p><strong>Actual Budget</strong> gave it nothing. It had up to ninety actions, spent on accounts, transactions, reports and schedules, and reported no bug. That made me trust the other four more.</p>

        <H>What it gets wrong</H>
        <p>Before this, I built twelve small pages, each with a working copy and a secretly broken one, and tested it on both. It got ten right.</p>
        <p>Of the two it got wrong, one worries me. A payment page charged you twice if you double-tapped Pay. The AI tapped again only after the first payment had finished, then wrote: &ldquo;SUCCESS. The payment idempotency rule held.&rdquo; People double-tap slow buttons. The AI was too patient to.</p>
        <p>The other was a false alarm: it failed a page that worked, over a nitpick. The <A href={`${REPO}/tree/main/benchmark`}>pages and every answer</A> are public.</p>
        <p>The model matters too. The one that scored ten also tested my demo shop, where a discount code raises the price, and reported no bugs. Claude Haiku 5.5 caught it.</p>

        <H>What I took from it</H>
        <p>None of these are exotic. They sit between features that each work alone: a fraction in a number box, a label after a date, a daily bill on a monthly calendar. Good projects with good tests still have them, because tests check what somebody thought of.</p>
        <p>I wouldn&apos;t trust an AI tester to say an app is fine. I do trust it to spend ten minutes being an awkward user, which nobody on a small team has time for.</p>

        <H>Try it on yours</H>
        <p>If you have Claude Code, this needs no API key:</p>
        <pre className="font-mono text-base bg-foreground/10 rounded-lg p-4 overflow-x-auto">npx github:Ary0520/Leaka-AI localhost:3000</pre>
        <p>Point it at something you own, on localhost or staging. There&apos;s a <A href={REPO}>self-hosted dashboard</A> as well, if you want to keep the tests. It&apos;s free, open source and still alpha. If it wastes your time with a false alarm, <A href={`${REPO}/issues`}>tell me</A>. That&apos;s the bug I most want to fix.</p>
        <p className="text-base text-muted-foreground pt-6">All five apps were tested on local copies in December 2026, and they&apos;re good projects run by generous people. AI helped me write the reports, the Wallos fix and this post.</p>
      </article>
      <FooterSection />
    </main>
  );
}
