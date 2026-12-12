import type { Metadata } from "next";
import { Sofia_Sans_Extra_Condensed } from "next/font/google";
import { Game } from "./game";
import { loadArena } from "./levels";

export const dynamic = "force-static";

const display = Sofia_Sans_Extra_Condensed({ subsets: ["latin"], weight: "900", variable: "--font-game" });

const title = "Bug or Not? You vs an AI tester";
const description = "Ten tiny apps, one rule each. Some are broken. Find the bugs before the clock runs out, then see if you beat the AI.";

export const metadata: Metadata = {
  title: { absolute: title },
  description,
  alternates: { canonical: "/play" },
  openGraph: { title, description, url: "/play", type: "website", siteName: "Leaka AI" },
  twitter: { card: "summary_large_image", title, description },
};

export default function PlayPage() {
  const { levels, model } = loadArena();
  return (
    <div className={display.variable}>
      <Game levels={levels} model={model} />
    </div>
  );
}
