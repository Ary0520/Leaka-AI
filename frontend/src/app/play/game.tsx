"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { Level, Verdict } from "./levels";
import s from "./play.module.css";

const REPO = "https://github.com/Ary0520/Leaka-AI";
const ADD_LEVEL = `${REPO}/blob/main/frontend/arena/README.md`;
const SITE = "https://www.leaka.live/play";
const ROUNDS = 10;
const SECONDS = 45;

interface Round {
  level: Level;
  buggy: boolean;
  you?: Verdict;
}

const shuffle = <T,>(items: T[]): T[] => {
  const a = [...items];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
};

function deal(levels: Level[]): Round[] {
  const picked = shuffle(levels).slice(0, ROUNDS);
  // Half buggy, half healthy, so always pressing one button gets you 50%.
  const flags = shuffle(picked.map((_, i) => i % 2 === 0));
  return picked.map((level, i) => ({ level, buggy: flags[i] }));
}

const truth = (r: Round): Verdict => (r.buggy ? "bug" : "no bug");
const aiSaid = (r: Round): Verdict => (r.level.ai ? r.level.ai[r.buggy ? "buggy" : "healthy"] : null);
const youWon = (r: Round) => r.you === truth(r);
const aiWon = (r: Round) => aiSaid(r) === truth(r);

export function Game({ levels, model }: { levels: Level[]; model: string | null }) {
  const [rounds, setRounds] = useState<Round[]>([]);
  const [at, setAt] = useState(0);
  const [left, setLeft] = useState(SECONDS);
  const [copied, setCopied] = useState(false);
  const nextRef = useRef<HTMLButtonElement>(null);

  const round = rounds[at];
  const answered = round?.you !== undefined;
  const over = rounds.length > 0 && at >= rounds.length;

  const start = () => {
    setRounds(deal(levels));
    setAt(0);
    setLeft(SECONDS);
    setCopied(false);
    window.scrollTo(0, 0);
  };

  const answer = useCallback(
    (you: Verdict) => setRounds((rs) => rs.map((r, i) => (i === at && r.you === undefined ? { ...r, you } : r))),
    [at],
  );

  const next = () => {
    setAt(at + 1);
    setLeft(SECONDS);
    window.scrollTo(0, 0);
  };

  useEffect(() => {
    if (!round || answered) return;
    if (left <= 0) {
      answer(null);
      return;
    }
    const t = setTimeout(() => setLeft(left - 1), 1000);
    return () => clearTimeout(t);
  }, [round, answered, left, answer]);

  useEffect(() => {
    if (answered) nextRef.current?.focus();
  }, [answered]);

  if (over) {
    const you = rounds.filter(youWon).length;
    const ai = rounds.filter(aiWon).length;
    const grid = rounds.map((r) => (youWon(r) ? "🟩" : "🟥")).join("");
    const text = `Bug or Not? I got ${you}/${rounds.length}. The AI tester got ${ai}/${rounds.length}.\n${grid}`;
    const full = `${text}\n${SITE}`;
    const headline = you > ai ? "You beat the AI." : you === ai ? "Dead level with the AI." : "The AI beat you.";
    return (
      <main className={s.page}>
        <section className={s.result}>
          <h1>{headline}</h1>
          <div className={s.scores}>
            <div className={s.score}><b>{you}</b><span>you, out of {rounds.length}</span></div>
            <div className={`${s.score} ${s.scoreAi}`}><b>{ai}</b><span>the AI, out of {rounds.length}</span></div>
          </div>
          <div className={s.actions}>
            <a className={s.btn} href={`https://x.com/intent/post?text=${encodeURIComponent(full)}`} target="_blank" rel="noopener noreferrer">Post on X</a>
            <a className={s.btn} href={`https://wa.me/?text=${encodeURIComponent(full)}`} target="_blank" rel="noopener noreferrer">Send on WhatsApp</a>
            <button className={s.btn} onClick={() => navigator.clipboard.writeText(full).then(() => setCopied(true))}>{copied ? "Copied" : "Copy score"}</button>
            <button className={s.btnPlain} onClick={start}>Play again</button>
          </div>
        </section>
        <section className={s.dare}>
          <h2>Think you can write one the AI misses?</h2>
          <p>A level is one small HTML file with one sneaky bug. Send it in. If the AI falls for it, your name goes on the board for as long as the level stands.</p>
          <div className={s.actions}>
            <a className={s.btnLight} href={ADD_LEVEL}>Write a level</a>
            <a className={s.btnGhost} href={REPO}>See the AI tester on GitHub</a>
          </div>
        </section>
        <section className={s.review}>
          <h2>Round by round</h2>
          <ol>
            {rounds.map((r) => (
              <li key={r.level.slug}>
                <strong>{r.level.title}</strong>
                <span>{r.buggy ? r.level.bug : "Nothing wrong with it."}</span>
                <em>You {youWon(r) ? "got it" : r.you === null ? "ran out of time" : "missed"} · AI {aiSaid(r) === null ? "gave no answer" : aiWon(r) ? "got it" : "missed"}</em>
              </li>
            ))}
          </ol>
        </section>
      </main>
    );
  }

  if (round) {
    const ai = aiSaid(round);
    const said = round.level.ai?.[round.buggy ? "saidBuggy" : "saidHealthy"];
    return (
      <main className={s.page}>
        <div className={s.table}>
          <header className={s.bar}>
            <span>Round {at + 1} of {rounds.length}</span>
            <span className={left <= 10 && !answered ? s.hurry : undefined} role="timer">{answered ? "" : `${left}s`}</span>
          </header>
          <div className={s.rule}>
            <span>The rule</span>
            <h1>{round.level.rule}</h1>
          </div>
          <iframe
            key={`${at}-${round.level.slug}`}
            className={s.app}
            title={`${round.level.title}: try it here`}
            // No allow-same-origin: contributed levels run in an isolated origin.
            sandbox="allow-scripts"
            srcDoc={round.buggy ? round.level.pages.buggy : round.level.pages.healthy}
          />
          {answered && (
            <div className={s.reveal} role="status">
              <h2>{youWon(round) ? "Right." : round.you === null ? "Out of time." : "Wrong."} {round.buggy ? "It has a bug." : "It works fine."}</h2>
              {round.buggy && <p>{round.level.bug}</p>}
              <p className={s.ai}>
                <strong>{ai === null ? "The AI gave no answer." : aiWon(round) ? "The AI got this one." : "The AI got this one wrong."}</strong>
                {said ? ` “${said}”` : ""}
              </p>
              <button ref={nextRef} className={s.btn} onClick={next}>{at + 1 === rounds.length ? "See your score" : "Next round"}</button>
            </div>
          )}
        </div>
        {!answered && (
          <div className={s.verdicts}>
            <button className={s.bug} onClick={() => answer("bug")}>Bug</button>
            <button className={s.not} onClick={() => answer("no bug")}>Not a bug</button>
          </div>
        )}
      </main>
    );
  }

  const scored = levels.filter((l) => l.ai && l.ai.outcome !== "no result");
  const standing = scored.filter((l) => l.ai!.outcome !== "beaten");
  return (
    <main className={s.page}>
      <section className={s.intro}>
        <div>
          <h1>Bug or<br />Not?</h1>
          <p>You get a tiny app and one rule. Poke at it. Does it break the rule? You have {SECONDS} seconds a round, {Math.min(ROUNDS, levels.length)} rounds, and an AI tester that already played the same ones.</p>
          <button className={s.play} onClick={start}>Play</button>
        </div>
        <div className={s.card} aria-hidden="true">
          <b>Checkout</b>
          <div><span>Desk lamp</span><span>$80.00</span></div>
          <div className={s.cardOk}><span>SAVE10: 10% off</span><span>applied</span></div>
          <div className={s.cardTotal}><span>Total</span><span>$88.00</span></div>
        </div>
      </section>
      <section className={s.board}>
        <div className={s.boardHead}>
          <h2>{standing.length ? `${standing.length} of ${scored.length} levels have fooled the AI` : "No level has fooled the AI yet"}</h2>
          <p>
            The AI is Leaka, an open-source tester{model ? ` running on ${model}` : ""}. It sees every level twice, once broken and once working, and has to call both.{" "}
            <a href={ADD_LEVEL}>Write a level that fools it</a> and your name goes here.
          </p>
        </div>
        <ul>
          {levels.map((l) => {
            const o = l.ai?.outcome;
            const stands = o && o !== "beaten" && o !== "no result";
            return (
              <li key={l.slug} className={stands ? s.stands : undefined}>
                <strong>{l.title}</strong>
                <span>by <a href={`https://github.com/${l.author}`}>{l.author}</a></span>
                <em>{!o || o === "no result" ? "Not played yet" : stands ? "Fooled the AI" : "AI beat it"}</em>
              </li>
            );
          })}
        </ul>
      </section>
      <footer className={s.foot}><a href="/">Leaka</a><a href={REPO}>GitHub</a></footer>
    </main>
  );
}
