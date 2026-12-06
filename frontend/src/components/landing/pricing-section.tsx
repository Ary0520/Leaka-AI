"use client";

import { useState, useRef } from "react";
import { ArrowRight, Check, Loader2 } from "lucide-react";
import { joinWaitlist } from "@/app/actions/waitlist";

export function PricingSection() {
  const [status, setStatus] = useState<"idle" | "loading" | "success" | "error">("idle");
  const formRef = useRef<HTMLFormElement>(null);

  async function handleWaitlist(formData: FormData) {
    setStatus("loading");
    const result = await joinWaitlist(formData);
    if (result.success) {
      setStatus("success");
      formRef.current?.reset();
    } else {
      setStatus("error");
    }
  }

  return (
    <section id="pricing" className="relative py-32 lg:py-40 border-t border-foreground/10">
      <div className="max-w-7xl mx-auto px-6 lg:px-12">
        {/* Header */}
        <div className="max-w-3xl mb-20">
          <span className="font-mono text-xs tracking-widest text-muted-foreground uppercase block mb-6">
            Pricing
          </span>
          <h2 className="font-display text-5xl md:text-6xl lg:text-7xl tracking-tight text-foreground mb-6">
            Free and
            <br />
            <span className="text-stroke">open source</span>
          </h2>
          <p className="text-lg text-muted-foreground max-w-xl">
            Self-host the whole platform for free under AGPL-3.0. You only pay your own model provider for the tokens your test runs use.
          </p>
        </div>

        {/* Waitlist CTA Area */}
        <div className="bg-foreground/5 border border-foreground/10 p-8 md:p-12 max-w-3xl mx-auto flex flex-col items-center text-center relative overflow-hidden">
          <div className="relative z-10 w-full flex flex-col items-center">
            <h3 className="font-display text-2xl md:text-3xl text-foreground mb-4">
              Want a hosted version?
            </h3>
            <p className="text-muted-foreground mb-8 max-w-md">
              We&apos;re considering a hosted Leaka Cloud so you don&apos;t have to run it yourself. Leave your email and we&apos;ll tell you if it happens.
            </p>
            
            <div className="w-full max-w-md min-h-[60px] relative flex justify-center">
              {status === "success" ? (
                <div className="absolute inset-0 flex flex-col items-center justify-center animate-in fade-in zoom-in duration-500">
                  <div className="w-full bg-primary/10 border border-primary/20 text-primary-foreground px-6 py-4 flex items-center justify-center gap-3">
                    <div className="w-8 h-8 rounded-full bg-primary/20 flex items-center justify-center shrink-0">
                      <Check className="w-4 h-4 text-primary" />
                    </div>
                    <span className="font-medium text-sm">You&apos;re on the list.</span>
                  </div>
                </div>
              ) : (
                <form 
                  ref={formRef} 
                  action={handleWaitlist} 
                  className={`w-full flex flex-col sm:flex-row gap-3 absolute inset-0 transition-all duration-500 ${
                    status === "loading" ? "opacity-70 scale-[0.98]" : "opacity-100 scale-100"
                  }`}
                >
                  <input
                    type="text"
                    name="company_website"
                    tabIndex={-1}
                    autoComplete="off"
                    aria-hidden="true"
                    className="hidden"
                  />
                  <input 
                    name="email"
                    type="email" 
                    placeholder="Your email" 
                    className="flex-1 px-4 py-3 bg-background border border-foreground/20 text-foreground placeholder:text-muted-foreground focus:outline-none focus:border-foreground transition-colors"
                    required
                    disabled={status === "loading"}
                  />
                  <button 
                    type="submit" 
                    disabled={status === "loading"}
                    className="px-6 py-3 bg-foreground text-background font-medium hover:bg-foreground/90 transition-all flex items-center justify-center gap-2 group disabled:cursor-not-allowed"
                  >
                    {status === "loading" ? "Joining..." : "Join Waitlist"}
                    {status === "loading" ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <ArrowRight className="w-4 h-4 transition-transform group-hover:translate-x-1" />
                    )}
                  </button>
                </form>
              )}
            </div>

            {status === "error" && (
              <p className="text-red-500 text-sm mt-4 animate-in fade-in">Something went wrong. Please try again.</p>
            )}

            <div className="flex items-center gap-4 w-full max-w-md mt-10 mb-6 transition-opacity duration-500">
              <div className="h-px bg-foreground/10 flex-1"></div>
              <span className="text-xs text-muted-foreground uppercase tracking-widest font-mono">OR</span>
              <div className="h-px bg-foreground/10 flex-1"></div>
            </div>

            <a 
              href="mailto:aryansinhag@leaka.live" 
              className="px-6 py-3 border border-foreground/20 text-foreground font-medium hover:bg-foreground/5 hover:border-foreground transition-all"
            >
              Talk to Founder
            </a>
          </div>
          
          {/* Subtle background glow when success */}
          <div className={`absolute inset-0 bg-primary/5 transition-opacity duration-1000 ${status === "success" ? "opacity-100" : "opacity-0"}`} />
        </div>

      </div>
    </section>
  );
}
