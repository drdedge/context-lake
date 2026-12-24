# Do agents find their way?

An invented firm with 2,100 pages, 36 questions with known answers, and a script that lets any agent answer them through
the assistant tools. It marks whether the answer and page were right, how many calls it took, how much text was read, and
how many calls came after the answer had already been shown. Results so far: [ADR-014, section 9](../../docs/adr/ADR-014-search-and-line-references.md).

1. Fill an empty lake: see the top of `world.py`.
2. Start the server on it, and set `ECL_URL`, `ECL_TOKEN_FILE` (a file holding an access token) and `ECL_NAV_RUNS` (a folder for the logs).
3. Give an agent the text from `python evals/navigation/agent.py brief`, a name for the run and a few question ids. It
   reads each question with `ask`, uses the tools with `call`, and hands in with `answer`.
4. Mark it: `python evals/navigation/agent.py mark RUN`.

Do not let the agent see `questions.json` or `world.py`. Questions `h1` to `h8` are held out: use them to check a change,
not to design one. `g1` to `g4` use house words that only a glossary explains.
