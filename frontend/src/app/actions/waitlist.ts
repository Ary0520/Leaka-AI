"use server";

import { headers } from "next/headers";
import { Resend } from "resend";

// The waitlist only records the address in a Resend audience. It deliberately
// sends no confirmation email: an unauthenticated form that emails any address
// it is given can be used to send spam from our domain.

const EMAIL_RE = /^[^\s@]{1,64}@[^\s@]{1,253}\.[^\s@]{2,63}$/;

// Best-effort per-IP limit. Serverless instances don't share memory, so this
// only slows down a single client hammering one instance; the real protection
// is that nothing is sent to the submitted address.
const WINDOW_MS = 10 * 60 * 1000;
const MAX_PER_WINDOW = 5;
const hits = new Map<string, number[]>();

function rateLimited(ip: string): boolean {
  const now = Date.now();
  const recent = (hits.get(ip) ?? []).filter((t) => now - t < WINDOW_MS);
  recent.push(now);
  hits.set(ip, recent);
  if (hits.size > 10_000) hits.clear();
  return recent.length > MAX_PER_WINDOW;
}

export async function joinWaitlist(formData: FormData) {
  try {
    // Honeypot: real users never see or fill this field.
    if (formData.get("company_website")) {
      return { success: true };
    }

    const email = String(formData.get("email") ?? "").trim().toLowerCase();
    if (email.length > 254 || !EMAIL_RE.test(email)) {
      return { success: false, error: "Invalid email address" };
    }

    const h = headers();
    const ip = (h.get("x-forwarded-for") ?? "").split(",")[0].trim() || "unknown";
    if (rateLimited(ip)) {
      return { success: false, error: "Too many attempts. Please try again later." };
    }

    const apiKey = process.env.RESEND_API_KEY;
    const audienceId = process.env.RESEND_AUDIENCE_ID;
    if (!apiKey || !audienceId) {
      console.error("Waitlist: RESEND_API_KEY or RESEND_AUDIENCE_ID is not set");
      return { success: false, error: "The waitlist is not configured." };
    }

    await new Resend(apiKey).contacts.create({ email, audienceId });
    return { success: true };
  } catch (error) {
    console.error("Waitlist error:", error);
    return { success: false, error: "Failed to join waitlist. Please try again." };
  }
}
