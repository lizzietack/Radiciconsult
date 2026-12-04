# Dashboard design rules

Adopted 2026-12-04, when the dashboard was redesigned at the user's request. The starting point was the
guidance in the open-source **ui-ux-pro-max** skill (github.com/nextlevelbuilder/ui-ux-pro-max-skill): its
rules for data-dense financial dashboards, dark mode, accessibility and charts. Where this project differs,
the reason is given below.

## What was adopted

**Layout**
- Dark, data-dense layout. Panels sit on a grid with 16 px gaps (12 px between KPI tiles); panel bodies have
  16 px padding and a small uppercase header.
- A sidebar grouped by job: Overview, then **Markets**, **AI team**, **Trading**, **System**. Each item has an
  icon (Lucide SVG, no emoji icons).
- Below 1024 px the sidebar becomes a drawer behind a menu button (Esc closes it, page scroll is locked while
  open). Checked at 375, 768, 1024 and 1440 px with no horizontal page scroll; wide tables scroll inside
  their panel.
- The header is sticky and always shows the "Research + paper trading only" badge (shortened to "Paper only"
  on phones, with the full text for screen readers), the clock in Africa/Accra (plus UTC from 768 px up) and
  the alert bell.
- The Overview opens with a KPI row: gold price and today's change, the current team decision, paper equity,
  Claude's hit rate on checked calls and unread alerts. Each tile links to its page and shows "—" with a
  reason when there is no real value. Nothing is filled in with placeholder numbers.

**Type**
- Fira Sans for text and Fira Code for numbers, both self-hosted (`@fontsource`, no request to Google).
- Numbers use tabular figures so columns line up and live values do not jitter.

**Colour**
- All colours are tokens in `frontend/app/globals.css` (CSS variables) and `tailwind.config.ts`; the charts
  read the same values from `frontend/lib/theme.ts`.
- Direction is never shown by colour alone: rises carry ▲ and falls ▼ with text, statuses carry a word next
  to the dot.
- Candles: up = hollow, outlined in teal `#26A69A`; down = filled red `#EF5350`, so they differ in shape, not
  only hue.

**Interaction and accessibility**
- Visible gold focus ring on every control (`:focus-visible`), a "Skip to content" link, hover states on
  rows, links and buttons, pointer cursor on clickable items.
- Shared component classes: `.tbl` (compact rows, sticky header, row hover), `.btn`, `.btn-ghost`, `.field`,
  `.chip`.
- `prefers-reduced-motion` turns off transitions and smooth scrolling.

## Deviations from the skill

| Skill suggestion | Here | Why |
|---|---|---|
| Green (or blue) accent for financial dashboards | **Gold** accent | The user chose to keep gold: the product is about gold and green already means "up". |
| Light mode alongside dark | Dark only | A trading screen used for long sessions; one theme keeps every contrast pair checked. |
| Landing-page pattern ("Enterprise Gateway") | Not used | This is a private tool with no marketing page. |
| 12-column grid on every page | Panel grids sized per page | The pages hold different numbers of panels; each uses 1, 2 or 3 columns by width. |

## Tokens

| Token | Value | Use |
|---|---|---|
| `ink-950` | `#020617` | page background |
| `ink-900` | `#0E1223` | panels |
| `ink-850` | `#141A2E` | inputs, hovered rows, tiles |
| `ink-800` / `ink-700` / `ink-600` | `#1C233B` / `#242D45` / `#334155` | dividers, borders |
| `gold-300` / `400` / `500` / `600` | `#F2D68C` / `#E8C468` / `#D4A937` / `#A88426` | accent, active item, warnings about blocked trades |
| `bull` | `#26A69A` | rises, healthy |
| `bear` | `#EF5350` | falls, errors |
| `warn` | `#EAB308` | warnings |
| `slate-500` | `#7C8BA1` (overridden) | secondary text |

## Contrast (text on the panel colour `#0E1223`, WCAG AA needs 4.5:1)

| Text | Ratio |
|---|---|
| `slate-400` body text | 7.25:1 |
| `slate-500` secondary text (overridden from Tailwind's `#64748B`, which was 3.9:1) | about 5:1 |
| `bull` | 6.2:1 |
| `bear` | 5.3:1 |

## When adding a page

Start with `PageHeader`, put content in `Panel`s, use `Kpi` for headline figures, `Row` for label/value
pairs, `Dir` for a direction, `.tbl` inside `.tbl-scroll` for tables, and `.btn` / `.field` for controls. Give
two-column page grids `grid-cols-1` so a wide table cannot stretch the page on a phone.
