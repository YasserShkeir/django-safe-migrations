# Accessibility

django-safe-migrations is a command-line tool. People meet it as text in a
terminal, as reports in other tools, and as documentation. This page says how
each of those is meant to work for everyone, and where it falls short today.

Last reviewed: 12 December 2026.

## Commitment

Output should be readable without colour, without Unicode and by other
programs. An accessibility problem is treated as a bug.

## What is covered

| Part                     | State                                                                                                                                                                                               |
| ------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Console report           | Every finding carries its severity as a word (`ERROR`, `WARNING`, `INFO`) and its rule ID, so colour is never the only signal. The symbols fall back to plain ASCII when the terminal is not UTF-8. |
| Colour                   | On for a terminal, off for a file or a pipe. `--no-color`, `--force-color` and the `NO_COLOR` environment variable are followed. This applies to versions after 0.8.2; see "Known limitations".     |
| Machine-readable reports | `--format json`, `sarif`, `github` and `gitlab` carry the same findings, so a code host or an editor can present them in its own accessible way.                                                    |
| Documentation            | Built with Material for MkDocs: light and dark themes, keyboard navigation and search. See "Known limitations" for the audit.                                                                       |

## Supported environments

Any terminal that shows text, on the Python and Django versions the README
lists. A UTF-8 terminal gets Unicode symbols; any other gets ASCII ones.

## Known limitations

- In 0.8.2 and earlier, `--no-color` and `NO_COLOR` are ignored when the
  output is a terminal. Redirect the output, or use `--format json`, to get
  plain text there. Fixed in the next release.
- An automated audit of the documentation's home page (AccessLint, WCAG 2.2
  level A and AA rules) found two kinds of problem. Links in the light theme
  have a contrast of 2.81:1, where 4.5:1 is the minimum. The theme also puts
  `aria-expanded` on its navigation elements, which is not allowed there.
  Neither is fixed yet. The dark theme was not audited, and the pages have not
  been audited one by one.
- Suggestions in the console report are in English only.
- Nobody has tested the output or the documentation with a screen reader yet.

## Reporting a barrier

Open an issue at
https://github.com/YasserShkeir/django-safe-migrations/issues/new/choose and
say what you were trying to do, what happened, and which terminal, browser or
assistive technology you use.
