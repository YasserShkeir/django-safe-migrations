# Accessibility

django-safe-migrations is a command-line tool. People meet it as text in a
terminal, as reports in other tools, and as documentation. This page says how
each of those is meant to work for everyone, and where it falls short today.

Last reviewed: 12 December 2026.

## Commitment

Output should be readable without colour, without Unicode and by other
programs. An accessibility problem is treated as a bug.

## What is covered

| Part                     | State                                                                                                                                                                                                                                                                                                                                                                  |
| ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Console report           | Every finding carries its severity as a word (`ERROR`, `WARNING`, `INFO`) and its rule ID, so colour is never the only signal. The symbols fall back to plain ASCII when the terminal is not UTF-8.                                                                                                                                                                    |
| Colour                   | On for a terminal, off for a file or a pipe. `--no-color`, `--force-color` and the `NO_COLOR` environment variable are followed. This applies from 0.8.3; see "Known limitations".                                                                                                                                                                                     |
| Machine-readable reports | `--format json`, `sarif`, `github` and `gitlab` carry the same findings, so a code host or an editor can present them in its own accessible way.                                                                                                                                                                                                                       |
| Documentation            | Built with Material for MkDocs: light and dark themes, keyboard navigation and search. Six pages (home, quick start, rules, configuration, custom rules, comparison) were audited with AccessLint, in both themes, for text contrast and for links that only colour sets apart: no violations. Links in text are underlined. See "Known limitations" for what remains. |

## Supported environments

Any terminal that shows text, on the Python and Django versions the README
lists. A UTF-8 terminal gets Unicode symbols; any other gets ASCII ones.

## Known limitations

- In 0.8.2 and earlier, `--no-color` and `NO_COLOR` are ignored when the
  output is a terminal. Redirect the output, or use `--format json`, to get
  plain text there. Fixed in 0.8.3.
- The documentation theme puts `aria-expanded` on its navigation elements,
  which is not allowed there. This is not fixed.
- Only the six pages named above were audited, and only by an automated tool.
- Suggestions in the console report are in English only.
- Nobody has tested the output or the documentation with a screen reader yet.

## Reporting a barrier

Open an issue at
https://github.com/YasserShkeir/django-safe-migrations/issues/new/choose and
say what you were trying to do, what happened, and which terminal, browser or
assistive technology you use.
