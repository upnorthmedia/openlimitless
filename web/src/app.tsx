import type { ComponentChildren } from "preact";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "preact/hooks";
import { AnswerPage } from "./answer.tsx";
import { questions } from "./asking.ts";
import { openFields } from "./correcting.tsx";
import { Icon, Mark } from "./icon.tsx";
import { Link } from "./link.tsx";
import { Message, ServerProblem, Waiting } from "./message.tsx";
import { goBack, type Place, place } from "./place.ts";
import { type Recaps, useRecaps } from "./recaps.tsx";
import { RecordingPage } from "./recording.tsx";
import { Recordings, type Timeline, useListed, useTimeline } from "./recordings.tsx";
import { scrollPage } from "./scroll.ts";
import { listed, Results, SearchField, useSearch } from "./search.tsx";
import { away, type Match, type Me, openSession, Refused, session, signOut } from "./server.ts";
import { ServerPage } from "./server-page/page.tsx";
import { SignIn } from "./sign-in.tsx";
import { Store, useStore } from "./store.ts";
import { Unreachable } from "./unreachable.tsx";

// styles.css has the same width.
const twoColumns = matchMedia("(min-width: 64rem)");
const wide = new Store(twoColumns.matches);
twoColumns.addEventListener("change", () => wide.set(twoColumns.matches));

const NO_MATCHES: Match[] = [];

export function App() {
  const now = useStore(session);
  const isAway = useStore(away);
  useEffect(() => {
    openSession();
  }, []);
  if (now.state === "out") return <SignIn ended={now.ended} />;
  if (now.state === "in") return <Home me={now.me} />;
  if (now.state === "asking" && !isAway) return <Waiting>Loading recordings</Waiting>;
  return (
    <>
      <header>
        <Mark />
      </header>
      <main>
        {isAway ? (
          <Unreachable />
        ) : (
          <ServerProblem title="Can't show your recordings" askAgain={openSession} />
        )}
      </main>
    </>
  );
}

function Home({ me }: { me: Me }) {
  const here = useStore(place);
  const isWide = useStore(wide);
  const isAway = useStore(away);
  const timeline = useTimeline();
  const inList = useListed(timeline.recordings);
  const recaps = useRecaps(timeline.recordings);
  const search = useSearch(here.query);
  const [, searchAgain] = search;
  const { askAgain: listAgain } = timeline;
  // An answer that is on its way then can still have the old title or the old words.
  const onCorrected = useCallback(() => {
    listAgain();
    searchAgain();
  }, [listAgain, searchAgain]);

  const hasList = Boolean(timeline.recordings?.length);
  // Stays the same when a newer one arrives, so that nobody loses what they are listening to.
  const first = useRef<string | null>(null);
  first.current ??= (inList[0] ?? timeline.recordings?.[0])?.id ?? null;
  // Not there after the page was loaded again. Then the search for the same words offers to ask.
  const asked = useStore(questions).get(here.question ?? "");
  const hasAnswer = Boolean(asked && !here.recording);
  const isTyping = useStore(openFields) > 0;
  const shown = here.recording ?? ((isWide || isTyping) && !hasAnswer ? first.current : null);
  const cited = useMemo(() => {
    if (asked?.state !== "answered") return undefined;
    const citations = asked.answer.claims.flatMap((claim) => claim.citations);
    return citations.find(({ recording, match }) => recording.id === shown && match.start_ms === here.at);
  }, [asked, shown, here.at]);
  const matches = useMemo(() => cited && [cited.match], [cited]);
  const found = search[0].state === "ready" && search[0].value.query === here.query ? search[0].value : null;
  const result =
    here.query && found ? listed(found).find(({ recording }) => recording.id === shown) : undefined;
  const known = timeline.recordings?.find(({ id }) => id === shown) ?? result?.recording ?? cited?.recording;
  useArrival(here, shown !== null);

  if (here.isServer)
    return (
      <>
        <Header server={me.server.name} />
        <ServerPage me={me} here={here} />
      </>
    );

  const notice = isAway && <Unreachable />;
  const isInList = hasList && (isWide || !(shown || hasAnswer));
  // Beside the page there can also be no list to choose from, once the server has said so.
  const isAlone = !isWide || (!hasList && (timeline.problem || timeline.recordings !== null));
  const toList = <Back to={here.query ? "Results" : "Recordings"} />;
  const list = hasList && (
    <>
      <SearchField query={here.query} />
      {isInList && notice}
      {here.query ? (
        <Results search={search} query={here.query} current={shown} question={asked ? here.question : null} />
      ) : (
        <Recordings timeline={timeline} recaps={recaps} current={shown} />
      )}
    </>
  );
  return (
    <>
      {(isWide || !(shown || hasAnswer)) && <Header server={me.server.name} hasLink />}
      <div class={isWide && hasList ? "columns" : undefined}>
        {isWide && hasList && (
          <nav key="list" aria-label="Recordings">
            {list}
          </nav>
        )}
        <main key="main">
          {shown ? (
            <RecordingPage
              key={shown}
              id={shown}
              known={known}
              matches={matches ?? result?.matches ?? NO_MATCHES}
              here={here}
              onAnswer={timeline.update}
              onCorrected={onCorrected}
              back={asked ? <Back to="Answer" /> : isAlone && toList}
              notice={!isInList && notice}
            />
          ) : asked && here.question ? (
            <AnswerPage
              key={here.question}
              question={here.question}
              asked={asked}
              here={here}
              back={isAlone && toList}
              notice={!isInList && notice}
            />
          ) : (
            <Titled>
              {list || (
                <>
                  {notice}
                  <NoRecordings timeline={timeline} recaps={recaps} />
                </>
              )}
            </Titled>
          )}
        </main>
      </div>
    </>
  );
}

function Back({ to }: { to: string }) {
  return (
    <button type="button" class="back" onClick={goBack}>
      <Icon name="left" />
      {to}
    </button>
  );
}

/** Puts the page and the focus where somebody who has just come here expects them. */
function useArrival(here: Place, hasRecording: boolean): void {
  // Once for each move, and not when the layout changes.
  useLayoutEffect(() => {
    // The words that are here already have gone to the moment, because a child's effects run before its parent's.
    const isAtMoment = here.recording && here.at !== null && document.querySelector(".transcript");
    if (!isAtMoment) scrollPage(hasRecording ? 0 : here.scrolled);
    // A new answer starts at its question. The row that asked it stays beside it, with the address they left.
    if (here.isServer || here.recording || (here.question && !here.from)) return;
    const links = [...document.querySelectorAll<HTMLElement>("header a, .rows a, .moments a")];
    // An answer can lead to one recording many times.
    const link =
      links.find((link) => link.getAttribute("href") === here.left) ??
      links.find((link) => here.from && link.dataset.recording === here.from);
    if (!link) return;
    const restored = here.by === "history";
    link.focus({ preventScroll: restored });
    // A key can open a recording before the browser has scrolled to its focused row.
    if (restored && !link.closest("nav")) {
      const { top, bottom } = link.getBoundingClientRect();
      if (top < 0 || bottom > innerHeight) link.scrollIntoView({ block: "center", behavior: "instant" });
    }
  }, [here.visit]);
}

function Titled({ children }: { children: ComponentChildren }) {
  useEffect(() => {
    document.title = "Recordings";
  }, []);
  return (
    <>
      <h1 class="spoken-only">Recordings</h1>
      {children}
    </>
  );
}

function NoRecordings({ timeline, recaps }: { timeline: Timeline; recaps: Recaps }) {
  if (!timeline.recordings) return <Recordings timeline={timeline} recaps={recaps} current={null} />;
  return (
    <Message icon="audio" title="No recordings yet">
      <p>Wear your pendant and talk. Recordings appear here after your iPhone backs them up.</p>
    </Message>
  );
}

function Header({ server, hasLink = false }: { server: string; hasLink?: boolean }) {
  const [problem, setProblem] = useState(false);
  async function leave(): Promise<void> {
    setProblem(false);
    try {
      await signOut();
    } catch (error) {
      setProblem(error instanceof Refused);
    }
  }
  return (
    <header>
      <Mark />
      <span class="server">{server}</span>
      {hasLink && (
        <Link class="link" id="to-server" to={{ isServer: true }}>
          Server
        </Link>
      )}
      <button type="button" class="button" onClick={leave}>
        Sign out
      </button>
      {problem && (
        <p role="alert" class="state">
          <Icon name="alert" />
          You're still signed in. Your server ran into a problem.
        </p>
      )}
    </header>
  );
}
