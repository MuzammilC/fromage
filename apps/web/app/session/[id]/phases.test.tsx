import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ChatLog,
  Countdown,
  DrawScreen,
  EndScreen,
  PartScreen,
  PrepScreen,
} from "./phases";

const noop = () => {};
const draws = [
  {
    part: "monologue_suivi",
    cards: [
      { item_id: "m1", candidate_brief: "Parlez de votre logement." },
      { item_id: "m2", candidate_brief: "Parlez de vos amis." },
    ],
  },
];

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(100_000);
});
afterEach(() => vi.useRealTimers());

describe("Countdown", () => {
  it("shows the time left to the agent's deadline", () => {
    const html = renderToStaticMarkup(
      <Countdown deadline={700_000} offset={0} label="Prep Time left" />,
    );
    expect(html).toContain("10:00");
  });

  it("corrects for a browser clock that runs ahead", () => {
    const html = renderToStaticMarkup(
      <Countdown deadline={190_000} offset={30_000} label="left" />,
    );
    expect(html).toContain("2:00");
  });

  it("stays at 0:00 after the deadline", () => {
    const html = renderToStaticMarkup(
      <Countdown deadline={50_000} offset={0} label="left" />,
    );
    expect(html).toContain("0:00");
  });
});

describe("DrawScreen", () => {
  it("shows both briefs with a button to keep each", () => {
    const html = renderToStaticMarkup(
      <DrawScreen
        draws={draws}
        chosen={{}}
        partName={() => "Monologue suivi"}
        onChoose={noop}
      />,
    );
    expect(html).toContain("Monologue suivi");
    expect(html).toContain("Parlez de votre logement.");
    expect(html).toContain("Parlez de vos amis.");
    expect(html.match(/Keep this one/g)).toHaveLength(2);
  });

  it("marks the kept card and disables the other", () => {
    const html = renderToStaticMarkup(
      <DrawScreen
        draws={draws}
        chosen={{ monologue_suivi: "m2" }}
        partName={(k) => k}
        onChoose={noop}
      />,
    );
    expect(html).toContain("Kept");
    expect(html).toMatch(/<button[^>]*disabled[^>]*>Keep this one/);
  });
});

describe("PrepScreen", () => {
  const briefs = [
    {
      part: "monologue_suivi",
      partName: "Monologue suivi",
      text: "Parlez de vos amis.",
    },
  ];

  it("shows the chosen briefs, a 10-minute countdown and the ready button", () => {
    const html = renderToStaticMarkup(
      <PrepScreen
        briefs={briefs}
        deadline={700_000}
        offset={0}
        readySent={false}
        onReady={noop}
      />,
    );
    expect(html).toContain("Parlez de vos amis.");
    expect(html).toContain("10:00");
    expect(html).toContain("I&#x27;m ready");
  });

  it("disables the ready button once sent", () => {
    const html = renderToStaticMarkup(
      <PrepScreen
        briefs={briefs}
        deadline={700_000}
        offset={0}
        readySent
        onReady={noop}
      />,
    );
    expect(html).toMatch(/<button[^>]*disabled[^>]*>Starting…/);
  });
});

describe("PartScreen", () => {
  it("shows the Part name, its timer, the brief and the chat", () => {
    const html = renderToStaticMarkup(
      <PartScreen
        partName="Exercice en interaction"
        brief="Vous êtes à la gare."
        deadline={340_000}
        offset={0}
        listening={false}
        onDone={noop}
      >
        <p>chat here</p>
      </PartScreen>,
    );
    expect(html).toContain("Exercice en interaction");
    expect(html).toContain("4:00");
    expect(html).toContain("Vous êtes à la gare.");
    expect(html).toContain("chat here");
    expect(html).not.toContain("J&#x27;ai terminé");
  });

  it("in the monologue, shows the Examiner listening and the J'ai terminé button", () => {
    const html = renderToStaticMarkup(
      <PartScreen
        partName="Monologue suivi"
        deadline={220_000}
        offset={0}
        listening
        onDone={noop}
      >
        {null}
      </PartScreen>,
    );
    expect(html).toContain("The Examiner is listening");
    expect(html).toContain("J&#x27;ai terminé");
  });
});

describe("EndScreen", () => {
  it("says the Mock is over and the Transcript is saved", () => {
    const html = renderToStaticMarkup(<EndScreen sessionId="s1" />);
    expect(html).toContain("The Mock is over");
    expect(html).toContain("Transcript is saved");
  });

  it("links to the Report of this Session", () => {
    const html = renderToStaticMarkup(<EndScreen sessionId="s1" />);
    expect(html).toContain('href="/session/s1/report"');
  });
});

describe("ChatLog", () => {
  it("labels speakers and shows when the Examiner is writing", () => {
    const html = renderToStaticMarkup(
      <ChatLog
        lines={[
          { from: "examiner", text: "Bonjour." },
          { from: "you", text: "Bonjour !" },
        ]}
        examinerTyping
      />,
    );
    expect(html).toContain("<strong>Examiner:</strong> Bonjour.");
    expect(html).toContain("<strong>You:</strong> Bonjour !");
    expect(html).toContain("The Examiner is writing…");
  });
});
