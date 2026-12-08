# Brainstorm: Replacing Low-Quality SVGs, AI-Slop Emojis, and Lucide Controls with Icons8 Liquid Glass & Monochrome White Glyphs

## Goal
Eliminate every inline/low-quality `<svg>` icon, `lucide-react` icon, and Unicode/AI-slop emoji (`🕷️`, `🎯`, `🤖`, `🛡️`, `🐍`, `✅`, `✓`, `✔`, `✕`, `★`, `⚙`, `⚔`, `⚖`, `📄`, `⚠`, `☰`, etc.) across `frontend/src/`, replacing them with curated, bundled **Icons8 Liquid Glass** (hero/feature cards & headers) and **Icons8 Monochrome White (`ios-glyphs` / `fluency-systems-regular` `#ffffff`)** PNG assets served from `frontend/public/icons8/` through a single typed `<Icons8Icon />` React component.

## User-Confirmed Preferences
1. **Visual family:** Liquid Glass (`liquid-glass`) + Monochrome White Glyphs (`ios-glyphs` / `fluency-systems-regular` `#ffffff`) matching SentinelNexus's dark `#0a0a0a` liquid-glass aesthetic.
2. **Delivery:** Downloaded & locally bundled inside `frontend/public/icons8/` (fetched cleanly from verified `https://img.icons8.com/` HTTP 200 endpoints during implementation) for instant loading, zero runtime 404s, and zero third-party hotlink latency.
3. **Scope:** Replace AI-slop emojis, hand-coded `<svg>` icons, AND `lucide-react` UI/sidebar icons across the entire `frontend/src/` tree.

## Inventory & Constraints
- **Target Scope:**
  - **6 files using `lucide-react`:** `AppShell.tsx`, `defense/page.tsx`, `StrixConsole.tsx`, `PentagiConsole.tsx`, `projects/page.tsx`, `heatmap/page.tsx`.
  - **~36 files containing UI emojis / dingbats or inline `<svg>` icons:** Landing `page.tsx`, `cyberpentest/page.tsx`, `docs/page.tsx`, `demo/page.tsx`, `api-reference/page.tsx`, `status/page.tsx`, `payment/{success,failure}/page.tsx`, `threats/*`, `agents/*`, `compliance/*`, `attack-graph`, `boardroom`, `copilot`, `digital-twin`, `explainability`, `features`, `insurance`, `login`, `signup`, `notifications`, `pricing`, `checkout`, `regulations`, `remediation`, `scanner`, `scans/[id]`, `security-telemetry`, `simulator`, `subscription`, `supply-chain`, `CardNav/CardNav.tsx`, and JSDoc/code comments in `components/index.ts`.
- **Non-icon SVG exception:** `frontend/src/components/GlassSurface/GlassSurface.jsx` contains `<svg><defs><filter><feDisplacementMap>` — a CSS glass distortion shader, NOT an icon; it MUST remain intact so Liquid Glass refraction continues working.
- **Asset Integrity:** Icons8 slugs vary (`terminal` vs `console`, `zap` vs `lightning-bolt`). A verification download script must confirm every icon returns HTTP `200` and `image/png` before bundling into `frontend/public/icons8/`.
- **Accessibility & Layout Stability:** Every `<Icons8Icon />` must render explicit `width`, `height`, `alt`, `decoding="async"`, `draggable={false}`, and support dark-mode crispness (`select-none pointer-events-none` inside buttons/badges).

## Acceptance Criteria
1. Zero remaining AI-slop Unicode emojis (`[\u{1F300}-\u{1FAFF}\u2600-\u27BF]` / `✓✔✕☰❖★⚙⚔⚖⚠`) in `frontend/src/**/*.tsx/.ts`.
2. Zero remaining icon `<svg>` elements or `lucide-react` imports in `frontend/src/` (only `GlassSurface.jsx`'s SVG displacement filter remains; `lucide-react` can also be cleanly removed or unused).
3. All bundled Icons8 PNG assets exist under `frontend/public/icons8/` and are rendered via `<Icons8Icon />` (`frontend/src/components/Icons8Icon.tsx`).
4. `cd frontend; npm run lint`, `cd frontend; npm run build`, and `.agents/skills/impeccable/scripts/impeccable.cmd detect --json` pass cleanly before commit & push.
