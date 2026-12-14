// Facts come from public pages only, each with its source. Re-check prices before changing CHECKED.

export const CHECKED = "14 December 2026";

export interface Tool {
  slug: string;
  name: string;
  /** Finishes "An open-source alternative to X". */
  headline: string;
  intro: string;
  price: { text: string; source: string; url: string }[];
  /** Where the paid tool is the better choice. */
  theirs: string[];
  closed?: boolean;
}

export const TOOLS: Tool[] = [
  {
    slug: "testrigor",
    name: "testRigor",
    headline: "An open-source alternative to testRigor",
    intro: "Both let you write browser tests in plain English. Leaka is open source and runs on your own machine, with your own model key.",
    price: [{ text: "testRigor doesn't list a price for its paid plans. Its free plan makes your tests public.", source: "testrigor.com", url: "https://testrigor.com/sign-up/" }],
    theirs: ["Native mobile and Windows desktop apps", "SOC 2 Type II and ISO 27001", "Years in production and a support team"],
  },
  {
    slug: "mabl",
    name: "mabl",
    headline: "An open-source alternative to mabl",
    intro: "mabl is a full testing platform sold by quote. Leaka covers browser tests for web apps, and you host it yourself.",
    price: [
      { text: "The median mabl buyer pays $36,000 a year, according to Vendr, which tracks software contracts.", source: "Vendr", url: "https://www.vendr.com/marketplace/mabl" },
      { text: "mabl's own site asks you to request a quote.", source: "mabl.com", url: "https://www.mabl.com/pricing" },
    ],
    theirs: ["API and performance testing", "Round-the-clock weekday support and a success manager", "A long record with large companies"],
  },
  {
    slug: "qa-wolf",
    name: "QA Wolf",
    headline: "An open-source alternative to QA Wolf",
    intro: "QA Wolf's managed service gives you engineers who write and maintain your tests. Leaka doesn't replace those people. It gives you the tool, to run yourself.",
    price: [
      { text: "Self-serve plans start at $50 a month, billed yearly. The managed service is priced by their sales team.", source: "qawolf.com", url: "https://www.qawolf.com/pricing" },
      { text: "The median QA Wolf buyer pays $83,100 a year, according to Vendr, across 58 purchases.", source: "Vendr", url: "https://www.vendr.com/marketplace/qa-wolf" },
    ],
    theirs: ["Real engineers who build and maintain your tests", "A coverage guarantee", "Tests on real iPhones"],
  },
  {
    slug: "rainforest-qa",
    name: "Rainforest QA",
    headline: "An open-source alternative to Rainforest QA",
    intro: "Both run browser tests without code. Leaka is open source and self-hosted, with no contract.",
    price: [{ text: "The median Rainforest QA buyer pays $62,400 a year, according to Vendr.", source: "Vendr", url: "https://www.vendr.com/marketplace/rainforest-qa" }],
    theirs: ["Human testers when you need them", "Someone to call when it breaks"],
  },
  {
    slug: "momentic",
    name: "Momentic",
    headline: "An open-source alternative to Momentic",
    intro: "Both use AI to test web apps from plain-English steps. Momentic is a hosted product. Leaka is code you can read, change and host.",
    price: [{ text: "Free with $50 of usage, then $500 a month including $500 of usage.", source: "momentic.ai", url: "https://momentic.ai/pricing" }],
    theirs: ["Hosted iOS and Android testing", "SOC 2 Type 2", "Nothing to install or run"],
  },
  {
    slug: "octomind",
    name: "Octomind",
    headline: "Octomind shut down. Here's an open-source option.",
    intro: "Octomind switched its product off at the end of May 2026. If you liked having AI write and run your browser tests, Leaka does that on your own machine. It's open source, so nobody can switch it off.",
    price: [{ text: "Octomind announced the closure in a letter to customers.", source: "archived letter", url: "https://web.archive.org/web/20260527011646id_/https://octomind.dev/blog/a-letter-to-our-users-customers-and-readers/" }],
    theirs: [],
    closed: true,
  },
  {
    slug: "bugster",
    name: "Bugster",
    headline: "Bugster closed. Here's an open-source option.",
    intro: "Bugster's founders closed it in May 2026, after two years. If you liked writing browser tests in plain English and letting AI run them, Leaka does that on your own machine. You have the code, so it keeps working whatever happens to us.",
    price: [{ text: "\"We've decided to close Bugster. The product is winding down, and the company will follow shortly after.\" The letter is dated 22 May 2026.", source: "bugster.dev", url: "https://www.bugster.dev/blog/a-letter-to-our-users" }],
    theirs: [],
    closed: true,
  },
  {
    slug: "web-eval-agent",
    name: "web-eval-agent",
    headline: "web-eval-agent was discontinued. Here's a tool that does the same job.",
    intro: "web-eval-agent, by Operative, let Claude Code or Cursor check a web app in a real browser. Leaka's MCP server does that too. It needs no separate account: it uses the Claude Code you already have, or your own model key.",
    price: [
      { text: "\"This project has been discontinued,\" says its README. The repository was archived on 27 June 2026.", source: "GitHub", url: "https://github.com/refreshdotdev/web-eval-agent" },
      { text: "To switch, add Leaka to your editor with one config entry.", source: "Setup steps", url: "https://github.com/Ary0520/Leaka-AI#use-it-without-the-dashboard" },
    ],
    theirs: [],
    closed: true,
  },
];
