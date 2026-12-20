# Open Doors design system

**Idea: the campus notice board, made precise.** Students miss opportunities because
deadlines are buried. Deadlines are therefore the hero of every screen: a dated stub on each
card, a "Closing soon" board on the landing page, and a highlighter mark that means one thing
only, *this closes soon*.

## Colour

| Token | Hex | Use |
| :--- | :--- | :--- |
| `--paper` | `#F4F6F3` | Page background (cool sage grey) |
| `--surface` | `#FFFFFF` | Cards, panels, dialogs |
| `--ink` | `#17211F` | Text, dark surfaces |
| `--muted` | `#55625E` | Secondary text (6.3:1 on white) |
| `--line` | `#D5DCD7` | Dividers, card outlines |
| `--control` | `#7A8681` | Form control borders (3.4:1 on white) |
| `--green` | `#1E6B52` | Primary actions, links, focus (white text 6.6:1) |
| `--green-tint` | `#E3EFEA` | Selected and informational fills |
| `--highlight` | `#FFE066` | **Only** for "closes soon" marks. Ink text on top. |
| `--danger` | `#B42318` | Destructive actions and errors |

No gradients, glass or glow. Shadows only on things that float (dialogs, drawer, toast).

## Type

- **Schibsted Grotesk** (700/800): headings, the date stubs, numbers. Tracking −0.02em at display sizes.
- **Atkinson Hyperlegible** (400/700): everything else. Designed for low-vision readers, which fits
  a platform about access to education.
- Scale (×1.25): 14 · 16 · 20 · 25 · 31 · 39 · 49 px; hero clamps 40→60 px.
- Sentence case everywhere. No all-caps labels, no tracked-out eyebrows.
- Body line length ≤ 70ch.

## Layout

- Left-aligned, max width 1180 px.
- Landing: headline + search + category chips on the left, the live "Closing soon" board on the right.
- Explore: a 260 px filter rail beside the results (stacks on mobile).
- Cards: date stub on the left (month / day / "deadline"), content on the right.
- Radii: 6 px controls, 10 px cards and panels, full for chips. One shadow style for floating layers.

## Motion

One moment only: the "Closing soon" rows enter in sequence on load. Everything else responds
to the user (dialogs, drawer, toast). `prefers-reduced-motion` turns all of it off.

## Words

Plain, active, sentence case. Buttons say what happens ("Register", "Save changes").
Empty states tell people what to do next. No emoji in the interface.
