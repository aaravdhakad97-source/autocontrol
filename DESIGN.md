# Lumisk design system: "Lamplight"

A calm, credible tool for people who want the best answer, not a neon "AI" poster. Warm graphite
surfaces, paper-white text, one gold accent used sparingly, an editorial serif for headlines and an
engineered sans for everything you work in. Every value below lives in `src/app/globals.css`
(`@theme`); components use the names, never raw values.

Not based on a reference library (UXKIN wasn't connected); it follows the owner's reference
(Claude Code: quiet, text-first, tool-like) without copying its brand.

## Color

| Token | Value | Role |
|---|---|---|
| `ink-950` | `#111110` | Page background |
| `ink-900` | `#161615` | Sidebar, panels, cards |
| `ink-850` | `#1b1b19` | Composer, inputs, menus, dialogs |
| `ink-800` | `#222220` | Raised surfaces, input hover |
| `ink-750` | `#292826` | Hover state on surfaces |
| `ink-700` | `#33322f` | Strong borders, dividers on raised surfaces |
| `ink-600` | `#45433f` | Scrollbar thumbs, disabled fills |
| `ink-500` | `#5e5c56` | Faint icons |
| `white` | `#edebe5` | Paper: primary text, primary buttons. Use opacity for secondary text: `/70` secondary, `/50` muted, `/35` faint (all pass 4.5:1 down to /50) |
| `accent` | `#e9b44c` | Gold: links, focus rings, active and selected states, the logo, the terminal prompt. Never large fills |
| `accent-strong` | `#f2c66e` | Accent hover |
| `accent-ink` | `#1a1406` | Text on an accent fill (badges) |
| `mint` | `#5dbb8a` | Success |
| `amber` | `#f0883e` | Warning (orange, so it never reads as the gold accent) |
| `rose` | `#ef6461` | Error, destructive |
| `chart-1…6` | gold, sage, sky, clay, lilac, sand | Data series in admin charts only |

Contrast: paper on `ink-950` is 15.9:1; `/50` paper is 5.3:1; gold on `ink-950` is 10.4:1.

## Typography

| Family | Use |
|---|---|
| **IBM Plex Sans** (`font-sans`, 400/500/600) | All UI and body text |
| **Newsreader** (`font-display`, serif) | Headlines: landing, page titles, the chat greeting. Never under 20px |
| **IBM Plex Mono** (`font-mono`, 400/500) | Code, terminal, file paths, model ids, numbers in tables |

Scale (size/line-height): 12/16 captions · 14/20 UI default · 16/26 body and messages · 20/28
section titles · 28/34 page titles · 40/44 hero (app) · 56/60 and 72/76 landing display only.
Body lines stay within 60–75 characters (chat column 768px).

## Spacing and layout

Tailwind's 4px scale. Gaps inside components 8–16px, between groups 24px, landing sections 96px
(64px on phones). Widths: chat column 768px, landing content 1120px, side panels 420–560px.
Left-aligned layouts by default; center only the chat greeting and short CTAs.

## Shape and depth

Radius: 6px chips and badges (`rounded-md`), 8px buttons and inputs (`rounded-lg`), 12px cards,
menus, panels and code (`rounded-xl`), 16px composer and dialogs (`rounded-2xl`). Full circles only
for avatars, status dots and round icon buttons. One shadow, for things that float (menus,
dialogs, toasts): `shadow-float`. No glows, no glass, no blur.

## Components

- **Primary button**: paper fill (`bg-white`), `text-ink-950`, 8px radius, 500 weight; hover
  slightly brighter; disabled 40% opacity. One per view.
- **Secondary button**: transparent, 1px `border-white/15`, paper text; hover `bg-white/[0.06]`.
- **Quiet button**: no border, `text-white/60`, hover paper text on `bg-white/[0.05]`.
- **Links**: gold, underline on hover.
- **Focus**: 2px gold outline, 2px offset, on every interactive element.
- **Inputs**: `ink-850` fill, 1px `border-white/10`, focus border gold.
- **Cards**: `ink-900` fill, 1px `border-white/[0.08]`, 12px radius, no shadow.
- **Navigation**: solid `ink-950`, 1px bottom border, 56px tall.
- **Terminal**: `#0e0e0d`, Plex Mono 13px, gold `$` prompt, stderr in rose, exit codes as chips.
- **Agent steps**: a quiet list of what the agent did (ran, opened, wrote), each expandable;
  narration in body text, tools in mono.

## Imagery and icons

The product is the picture: real chat, real terminal output, real files. No abstract blobs, no
stock 3D, no gradient meshes. Icons: lucide only, 1.75 stroke, 16px in UI and 20px in features.
No sparkles as a symbol for "AI". The landing hero shows a real site Lumisk built from one
message, untouched, with its photo credit (`src/components/landing/made/`); replace it only with another real
result, never a mock-up. The robot mascot stays as a small flat character (paper outline,
gold eyes) for empty states and the 404 page.

## Answers

Formulas render with KaTeX (loaded only when an answer has one); `$` alone never starts a formula, so prices
stay text. Tables sit in a 12px rounded frame with hairline rows and tabular numbers.

## Motion

150–200ms ease-out for hovers, menus and panels. No infinite decorative animation; loading
skeletons only. The hero picture settles in once on load. Everything respects `prefers-reduced-motion`.

## Avoid

Purple-to-blue or rainbow gradients, gradient text, glassmorphism, glow shadows, aurora or grid
backgrounds, pill-shaped everything, three identical feature cards, emoji as icons, every section
centered.
