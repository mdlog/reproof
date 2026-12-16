# Reproof docs: writing conventions

Source pages live in `content/<section>/<slug>.md` and are rendered by `build.py` to
`landing/site/docs/<section>/<slug>/index.html`. The site is https://reproof.mdloglabs.org/docs/.

## Build

The rendered HTML is committed, so the landing image needs no build step. After editing a page, rebuild and
commit the output with it:

```
python3 -I landing/docs-src/build.py --check
```

It needs the `markdown` and `pygments` packages (Ubuntu: `python3-markdown python3-pygments`). `--check`
fails on any broken internal link or anchor. The build also writes `site/404.html`, `site/sitemap.xml`,
`site/robots.txt` and the search index `site/docs/search.json`. A new page must be added to `NAV` in
`build.py`; the build refuses pages that are missing from it.

## File format

Every page starts with front matter, and has no H1 (the template renders `title` as the H1):

```
---
title: Round lifecycle
description: What happens between a validator picking a task and the chain paying a miner.
---
```

- `title`: sentence case, short (2–5 words). It is also the sidebar label.
- `description`: one sentence, at most 160 characters. Used as the lead paragraph, the meta description
  and in search results. Do not repeat it as the first paragraph of the body.

## Markdown that the renderer supports

- `##` and `###` headings. They form the "On this page" table of contents. Do not skip levels.
- GitHub tables, fenced code blocks with a language (`bash`, `json`, `solidity`, `python`, `c`,
  `text`, `ini`, `powershell`). Put commands and their output in separate blocks: a command block
  is copied with one click, so it must contain only what a reader should run. No `$` prompts.
- Callouts, GitHub alert syntax, one of NOTE, TIP, IMPORTANT, WARNING, CAUTION:

  ```
  > [!NOTE]
  > Text of the note.
  ```

- Cards (a grid of links, for overview pages):

  ```
  {{cards}}
  - [Quickstart](/docs/get-started/quickstart/): Send a report and read its verdict in five minutes.
  - [Run a miner](/docs/guides/run-a-miner/): Earn by proving bugs with working exploits.
  {{/cards}}
  ```

- Steps (a numbered procedure with a visual rail), wrapping an ordinary ordered list whose items
  start with a bold title:

  ```
  {{steps}}
  1. **Submit the report.** Text...
  2. **Wait for the verdict.** Text...
  {{/steps}}
  ```

- Diagrams, on a line of their own: `{{diagram:architecture}}`, `{{diagram:round}}`,
  `{{diagram:weights}}`. The site owner draws them; only place them.

## Links

- Between docs pages: absolute path with a trailing slash, for example
  `/docs/how-it-works/canaries/` or `/docs/reference/spec/#effect-kinds`.
- Heading anchors: the heading lowercased, punctuation removed, spaces turned into hyphens
  (`## Effect kinds` → `#effect-kinds`).
- Source code and repository docs: `https://github.com/mdlog/reproof/blob/main/<path>`.
- Live status page: https://mdlog.github.io/reproof/

## Page map (use these exact paths when linking)

| Section | Path | Title |
|---|---|---|
| Get started | /docs/ | Overview |
| | /docs/get-started/quickstart/ | Quickstart |
| | /docs/get-started/concepts/ | Core concepts |
| How it works | /docs/how-it-works/architecture/ | Architecture |
| | /docs/how-it-works/round/ | Round lifecycle |
| | /docs/how-it-works/oracle/ | Oracle and sandbox |
| | /docs/how-it-works/canaries/ | Canaries |
| | /docs/how-it-works/verdicts/ | Verdicts |
| | /docs/how-it-works/incentives/ | Scoring and incentives |
| | /docs/how-it-works/economics/ | Emissions and economics |
| | /docs/how-it-works/security/ | Security model |
| Guides | /docs/guides/send-reports/ | Send reports |
| | /docs/guides/run-a-miner/ | Run a miner |
| | /docs/guides/miner-policies/ | Miner policies |
| | /docs/guides/run-a-validator/ | Run a validator |
| Reference | /docs/reference/cli/ | CLI |
| | /docs/reference/spec/ | Spec format |
| | /docs/reference/testnet/ | Testnet deployment |
| | /docs/reference/limits/ | Limits and roadmap |
| | /docs/reference/faq/ | FAQ |

The Overview page is `content/index.md` (no section folder).

## Voice

- US English. Plain, precise, present tense. Second person ("you") in guides. Short paragraphs.
- No marketing language: no "revolutionary", "seamless", "cutting-edge", "powerful", no exclamation
  marks. Say what happens and what it costs.
- Every number, flag, file path, default and behavior must come from the repository (code or
  `docs/`, `README.md`) or from a measured run in this project, with its date. If you cannot verify a
  claim, leave it out.
- Be honest about limits. Things that are true today and must not be overstated:
  - one validator (the subnet owner's), on testnet only, netuid 709;
  - the intake is a directory on the validator's machine; there is no hosted API yet;
  - on testnet, UIDs 1 and 5 run the `reference` policy, which does not use AI and does not read the
    report; UID 6 runs the `agent` policy with SubQ Savant (Claude for its first 40 minutes, on
    15 December 2026); it handles EVM only and its record is short;
  - the Docker sandbox uses the default runtime; gVisor support exists in the runner but is not
    exposed by the CLI;
  - performance on code no miner has seen has not been measured;
  - testnet emissions have no market value; nobody pays per verdict yet.
- Never include secrets, password files, personal names, e-mail addresses, home-directory paths of
  the operator, or anything about the private canaries beyond the fact that they exist.
  Use generic paths (`~/reproof`, `mywallet`) in examples.
