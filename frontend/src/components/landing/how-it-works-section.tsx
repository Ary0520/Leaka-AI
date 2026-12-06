"use client";

import { useEffect, useRef, useState } from "react";

const steps = [
  {
    number: "I",
    title: "Connect your app",
    description: "Give Leaka a staging URL and a way in: a test login, your browser session synced with the extension, or a token from your auth API. Leaka then explores the app and maps its pages, forms and flows.",
  },
  {
    number: "II",
    title: "Describe the flow",
    description: "Write what should happen, in a sentence: \"Sign in, add the Pro plan to the cart and check out with the test card.\" Add hard checks, like the final URL or text that must appear, if you want them.",
  },
  {
    number: "III",
    title: "The agent runs it",
    description: "A browser agent works through your app the way a user would, reading the screen instead of relying on CSS selectors. Run it from the dashboard, on a schedule from CI, or from Claude Code over MCP.",
  },
  {
    number: "IV",
    title: "Get the evidence",
    description: "Pass or fail with screenshots of every step, the network log, console errors and a likely cause. Failures go to Slack with the screenshot, and to Jira or Linear as a ticket.",
  },
];

const exampleSteps = [
  { ok: true, text: "Signed in as qa+staging@acme.test" },
  { ok: true, text: "Opened Pricing, selected Pro" },
  { ok: true, text: "Entered test card 4242 4242 4242 4242" },
  { ok: false, text: "Clicked Pay: error banner \"Payment intent failed\"" },
];

export function HowItWorksSection() {
  const [activeStep, setActiveStep] = useState(0);
  const [isVisible, setIsVisible] = useState(false);
  const sectionRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) setIsVisible(true);
      },
      { threshold: 0.1 }
    );

    if (sectionRef.current) observer.observe(sectionRef.current);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const interval = setInterval(() => {
      setActiveStep((prev) => (prev + 1) % steps.length);
    }, 5000);
    return () => clearInterval(interval);
  }, []);

  return (
    <section
      id="how-it-works"
      ref={sectionRef}
      className="relative py-24 lg:py-32 bg-foreground text-background overflow-hidden"
    >
      {/* Diagonal lines pattern */}
      <div className="absolute inset-0 opacity-[0.03] pointer-events-none">
        <div className="absolute inset-0" style={{
          backgroundImage: `repeating-linear-gradient(
            -45deg,
            transparent,
            transparent 40px,
            currentColor 40px,
            currentColor 41px
          )`
        }} />
      </div>

      <div className="relative z-10 max-w-[1400px] mx-auto px-6 lg:px-12">
        {/* Header */}
        <div className="mb-16 lg:mb-24">
          <span className="inline-flex items-center gap-3 text-sm font-mono text-background/50 mb-6">
            <span className="w-8 h-px bg-background/30" />
            Process
          </span>
          <h2
            className={`text-4xl lg:text-6xl font-display tracking-tight transition-all duration-700 ${
              isVisible ? "opacity-100 translate-y-0" : "opacity-0 translate-y-4"
            }`}
          >
            From one sentence
            <br />
            <span className="text-background/50">to a bug report.</span>
          </h2>
        </div>

        {/* Main content */}
        <div className="grid lg:grid-cols-2 gap-16 lg:gap-24">
          {/* Steps */}
          <div className="space-y-0">
            {steps.map((step, index) => (
              <button
                key={step.number}
                type="button"
                onClick={() => setActiveStep(index)}
                className={`w-full text-left py-8 border-b border-background/10 transition-all duration-500 group ${
                  activeStep === index ? "opacity-100" : "opacity-40 hover:opacity-70"
                }`}
              >
                <div className="flex items-start gap-6">
                  <span className="font-display text-3xl text-background/30">{step.number}</span>
                  <div className="flex-1">
                    <h3 className="text-2xl lg:text-3xl font-display mb-3 group-hover:translate-x-2 transition-transform duration-300">
                      {step.title}
                    </h3>
                    <p className="text-background/60 leading-relaxed">
                      {step.description}
                    </p>
                    
                    {/* Progress indicator */}
                    {activeStep === index && (
                      <div className="mt-4 h-px bg-background/20 overflow-hidden">
                        <div 
                          className="h-full bg-background w-0"
                          style={{
                            animation: 'progress 5s linear forwards'
                          }}
                        />
                      </div>
                    )}
                  </div>
                </div>
              </button>
            ))}
          </div>

          {/* Example run report */}
          <div className="lg:sticky lg:top-32 self-start">
            <div className="border border-background/10 overflow-hidden rounded-lg">
              {/* Window header */}
              <div className="px-6 py-4 border-b border-background/10 flex items-center justify-between bg-background/5">
                <div className="flex gap-2">
                  <div className="w-3 h-3 rounded-full bg-background/20" />
                  <div className="w-3 h-3 rounded-full bg-background/20" />
                  <div className="w-3 h-3 rounded-full bg-background/20" />
                </div>
                <span className="text-xs font-mono text-background/40">example run · illustrative</span>
              </div>

              {/* Example run report (illustrative) */}
              <div className="p-6 lg:p-8 bg-background/5 font-mono text-sm space-y-6">
                <div>
                  <div className="text-background/40 text-xs uppercase tracking-widest mb-2">Test</div>
                  <div className="text-background/90 leading-relaxed">
                    Sign in, buy the Pro plan with the test card, and check the receipt page.
                  </div>
                </div>
                <div className="space-y-3">
                  {exampleSteps.map((step) => (
                    <div key={step.text} className="flex items-start gap-3">
                      <span className={step.ok ? "text-green-400" : "text-red-400"}>{step.ok ? "✓" : "✗"}</span>
                      <span className={step.ok ? "text-background/70" : "text-background"}>{step.text}</span>
                    </div>
                  ))}
                </div>
                <div className="grid grid-cols-2 gap-px bg-background/10 border border-background/10">
                  <div className="bg-foreground p-4">
                    <div className="text-background/40 text-xs uppercase tracking-widest mb-1">Verdict</div>
                    <div className="text-red-400">Failed at step 4</div>
                  </div>
                  <div className="bg-foreground p-4">
                    <div className="text-background/40 text-xs uppercase tracking-widest mb-1">Likely cause</div>
                    <div className="text-background">Product bug (POST /api/checkout → 500)</div>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2 text-xs">
                  {["4 screenshots", "Network log", "Console errors", "Slack alert sent", "Jira ticket filed"].map((tag) => (
                    <span key={tag} className="px-3 py-1 border border-background/15 text-background/60">{tag}</span>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <style jsx>{`
        @keyframes progress {
          from { width: 0%; }
          to { width: 100%; }
        }
      `}</style>
    </section>
  );
}
