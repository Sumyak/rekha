# Design

How this product looks and behaves. The `design` skill reads this first and adds to it last.

## Products the owner likes

A dense work tool for the staff screens; a calm dashboard for the order tables

(From setup: the owner's words, or Rekha's default when the owner skipped the look. Add products here, and what to take from each one.)

## Feel

*A proposal from Rekha, based on the answers above and the main device. Confirm it or change it.*

Calm and clear on a phone and on a wide screen: the same words and the same order, laid out for each.

## Tokens

Every colour, type size, space and corner radius comes from the Tailwind theme in `frontend/src/styles/theme.css`, as `@theme` variables in these groups: `--color-*`, `--font-*`, `--text-*`, `--spacing`, `--radius-*`. Screens are built from the shared components in `frontend/src/shared/ui/`. A check refuses styles outside them.

Add a token there first, then use it. Write the new token's name and purpose here.

## Do and don't

Add an example each time you learn one.

### Do
- Use the shared components and the tokens.
- Give every screen a loading, an empty and an error state.

### Don't
- Use colour as the only signal.
- Write a one-off style or a raw colour value.

## Access

The level is **WCAG AA**: browser tests check every screen in the screen map against it, and a keyboard-only run covers the first flow.
