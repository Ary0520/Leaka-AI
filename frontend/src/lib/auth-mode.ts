// Auth mode, mirrored from the backend's LEAKA_AUTH_MODE.
//   local     single user, no sign-in, no Supabase env vars needed
//   supabase  Google sign-in through Supabase (needs the two NEXT_PUBLIC_SUPABASE_* vars)
// Unset: "supabase" when both Supabase vars are present, "local" when neither is.
// Exactly one of them is a config error and throws, never a silent local mode.
//
// NEXT_PUBLIC_* values are inlined at BUILD time (docker: build args), so these
// must be read as literal `process.env.NEXT_PUBLIC_X` expressions.

export type AuthMode = "local" | "supabase";

export function getAuthMode(): AuthMode {
  const explicit = (process.env.NEXT_PUBLIC_LEAKA_AUTH_MODE || "").trim().toLowerCase();
  const url = (process.env.NEXT_PUBLIC_SUPABASE_URL || "").trim();
  const anon = (process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || "").trim();

  if (explicit && explicit !== "local" && explicit !== "supabase") {
    throw new Error(
      `NEXT_PUBLIC_LEAKA_AUTH_MODE=${explicit} is not valid; use "local" or "supabase".`,
    );
  }
  if (explicit === "local") return "local";
  if (explicit === "supabase") {
    if (!url || !anon) {
      throw new Error(
        "NEXT_PUBLIC_LEAKA_AUTH_MODE=supabase needs NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY.",
      );
    }
    return "supabase";
  }
  if (url && anon) return "supabase";
  if (url || anon) {
    throw new Error(
      "Supabase is half-configured: set both NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY, " +
        "or neither (single-user local mode).",
    );
  }
  return "local";
}

export const isLocalMode = () => getAuthMode() === "local";

// The fixed user the backend uses in local mode (backend/app/auth.py LOCAL_USER_ID).
export const LOCAL_USER = {
  id: "00000000-0000-4000-8000-000000000001",
  email: "admin@localhost",
  user_metadata: { full_name: "Local admin" },
} as const;
