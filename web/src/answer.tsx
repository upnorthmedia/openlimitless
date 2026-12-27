import { type ComponentChildren, Fragment } from "preact";
import { useEffect, useLayoutEffect, useRef } from "preact/hooks";
import { type Asked, askModel } from "./asking.ts";
import { Icon } from "./icon.tsx";
import { Link } from "./link.tsx";
import { Message } from "./message.tsx";
import { allow, allowed, companyOf, takeBack } from "./permission.ts";
import { goBack, type Place } from "./place.ts";
import { type AskAnswer, away, type Claim, session } from "./server.ts";
import { useStore } from "./store.ts";
import { fullNameOf, momentOf } from "./text.ts";

/** Offers to answer what was typed, above the recordings that a search for it found. */
export function AskRow({
  query,
  question,
  isOpen,
}: {
  query: string;
  /** The question whose answer is open, or led to the recording that is. */
  question: string | null;
  isOpen: boolean;
}) {
  const isSame = query === question;
  const row = useRef<HTMLDivElement>(null);
  const company = useStore(session, (now) => now.state === "in" && companyOf(now.me));
  const isAllowed = useStore(allowed) === company;
  return (
    <div class="rows" ref={row}>
      <Link
        class="row"
        to={{ query, question: query }}
        isCurrent={isSame && isOpen}
        // From a moment of its answer this leads back to it.
        onOpen={() => isSame || askModel(query)}
      >
        <Icon name="ask" />
        <span class="body">
          <span class="about">Ask "{query}"</span>
        </span>
        <Icon name="right" />
      </Link>
      {company && isAllowed && (
        <p class="company secondary">
          <span>
            Your questions go to <HostName>{company}</HostName>
          </span>
          <button
            type="button"
            class="link"
            onClick={() => {
              takeBack();
              // This button goes, and the focus would go with it.
              row.current?.querySelector("a")?.focus();
            }}
          >
            Stop sending
          </button>
        </p>
      )}
    </div>
  );
}

/** Stays on one line when it fits there, and otherwise goes on before a dot, so nobody reads another name. */
function HostName({ children, end = "" }: { children: string; end?: string }) {
  const [first, ...rest] = children.split(".");
  return (
    <span class="host">
      {first}
      {rest.map((part, index) => (
        <Fragment key={index}>
          <wbr />.{part}
        </Fragment>
      ))}
      {end}
    </span>
  );
}

/** The answer to a question, each part with the moments it was said, or why there is none. */
export function AnswerPage({
  question,
  asked,
  here,
  back,
  notice,
}: {
  question: string;
  asked: Asked;
  here: Place;
  back: ComponentChildren;
  /** What the app has to say, where the list isn't there to say it. */
  notice: ComponentChildren;
}) {
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    document.title = "Answer";
  }, []);
  useLayoutEffect(() => title.current?.focus({ preventScroll: true }), [here.visit]);
  return (
    <>
      <div class="top">
        {back}
        {notice}
      </div>
      <section class="answer">
        <h1 ref={title} tabIndex={-1}>
          {question}
        </h1>
        <Outcome question={question} asked={asked} query={here.query} />
        <p class="spoken-only" role="status">
          {asked.state === "answered" && (asked.answer.claims.length ? "Answer ready" : "No answer found")}
          {asked.state === "needs-permission" && "Your question has not been sent yet"}
        </p>
      </section>
    </>
  );
}

function Outcome({ question, asked, query }: { question: string; asked: Asked; query: string }) {
  const isAway = useStore(away);
  switch (asked.state) {
    case "asking":
      return (
        <div class="waiting">
          <p>Looking through your transcripts</p>
          <p class="secondary">This can take a few minutes.</p>
        </div>
      );
    case "needs-permission":
      return <Permission host={asked.host} question={question} />;
    case "answered":
      return <Answered answer={asked.answer} question={question} query={query} />;
    case "refused":
      return (
        <NotAnswered question={question}>
          {/* 424 is about the model, and says what to do. */}
          {asked.error.status === 424
            ? asked.error.reason
            : "Your server ran into a problem. Its log has the details."}
        </NotAnswered>
      );
    case "lost":
      // The page already says that the server is not reachable, and asking can't help until it is.
      if (isAway) return null;
      return (
        <NotAnswered question={question}>
          The connection to your server was lost before the answer came.
        </NotAnswered>
      );
  }
}

/** Asks, before the first question to a company, whether it may have it. */
function Permission({ host, question }: { host: string; question: string }) {
  return (
    <div class="permission">
      <Message
        icon="ask"
        title={
          <>
            Send your questions to <HostName end="?">{host}</HostName>
          </>
        }
      >
        <p>
          The company behind this address would get this question, the lines that may answer it and the names
          you gave their speakers. Audio is never sent.
        </p>
        <p>It already gets the words of every transcript, because your server's own settings send them.</p>
        <p>
          Your yes covers later questions in this browser too, until you sign out or press Stop sending above
          the search results.
        </p>
        <div class="choices">
          <button
            type="button"
            class="button primary"
            onClick={() => {
              allow(host);
              askModel(question);
            }}
          >
            Send question
          </button>
          <button type="button" class="button" onClick={goBack}>
            Don't send
          </button>
        </div>
      </Message>
    </div>
  );
}

function NotAnswered({ question, children }: { question: string; children: ComponentChildren }) {
  return (
    <div role="alert">
      <Message icon="alert" title="Can't answer">
        <p>{children}</p>
        <button type="button" class="button" onClick={() => askModel(question)}>
          Try again
        </button>
      </Message>
    </div>
  );
}

function Answered({
  answer: { claims, notice },
  question,
  query,
}: {
  answer: AskAnswer;
  question: string;
  query: string;
}) {
  return (
    <>
      {notice && <p class="notice">{notice}</p>}
      {claims.length ? (
        <>
          {claims.map((claim, index) => (
            // By its place, because a model can say the same thing twice.
            <Part key={index} claim={claim} question={question} query={query} />
          ))}
          <p class="note">
            A language model wrote this, and it can be wrong. Press a moment to hear what was said.
          </p>
        </>
      ) : (
        <Message icon="ask" title="No answer found">
          <p>Nothing in your transcripts answers this. Try asking it in other words.</p>
        </Message>
      )}
    </>
  );
}

function Part({ claim, question, query }: { claim: Claim; question: string; query: string }) {
  return (
    <div class="part">
      <p>{claim.text}</p>
      <ul class="items moments">
        {claim.citations.map(({ recording, match }) => (
          <li key={`${recording.id} ${match.start_ms} ${match.end_ms}`}>
            <Link to={{ recording: recording.id, query, at: match.start_ms, question }} plays>
              <span class="time">
                <span class="spoken-only">Play from </span>
                {momentOf(match, recording.duration_ms)}
              </span>
              <span>
                "{match.text}"<span class="said">{fullNameOf(recording)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
