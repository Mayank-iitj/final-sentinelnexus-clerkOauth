# Implementation Plan: Platform-Wide Icons8 Liquid Glass & Monochrome White Migration

## Step 1: Verify, Download & Bundle Curated Icons8 Assets (`frontend/public/icons8/` + `frontend/src/components/Icons8Icon.tsx`)
- Resolve exact HTTP `200` Icons8 slugs across:
  - **`liquid-glass` (96x96)**: Hero stats, Core Capabilities cards, Showcase/Pentest feature cards, pillar headers, dashboard cards, empty states, payment success/failure badges (`shield`, `radar`, `bot`, `bug`, `lock`, `key`, `globe`, `database`, `server`, `activity`, `layers`, `document`, `bell`, `settings`, plus verified slugs for spider/terminal/folder/lightning/cpu/sliders/check/error/etc.).
  - **`ios-glyphs` / `fluency-systems-regular` (48x48 `#ffffff`)**: Crisp monochrome white UI control glyphs (menu hamburger, close X, external link, arrow right, copy clipboard, refresh/spinner, github, upload, play/pause/stop, search, checkmark, warning).
- Download all verified PNGs into `frontend/public/icons8/glass/<name>.png` and `frontend/public/icons8/glyph/<name>.png` via a deterministic script (confirming HTTP 200 + `image/png` magic bytes on every single file).
- Build `frontend/src/components/Icons8Icon.tsx` exporting typed `<Icons8Icon name="..." variant="glass" | "glyph" size={...} className="..." alt="..." />` + spinning helper (`spin` prop for active loading indicators).
- **Verification:** Confirm every icon file in `frontend/public/icons8/` is a valid non-empty PNG and `npx tsc --noEmit frontend/src/components/Icons8Icon.tsx` / `npm run build` has no import errors.

## Step 2: Core Shell, Landing Page, Docs, Auth & Navigation (`AppShell`, `CardNav`, `page.tsx`, `docs`, `api-reference`, `demo`, `features`, `pricing`, `checkout`, `payment/*`, `login`, `signup`, `status`, `components/index.ts`)
- Replace sidebar `lucide-react` icons & mobile inline menu `<svg>` in `frontend/src/components/AppShell.tsx` with `<Icons8Icon />`.
- Replace `ArrowUpRight` `<svg>` in `frontend/src/components/CardNav/CardNav.tsx`.
- Replace all inline `<svg>` icons, raw text glyphs (`</>`, `!>`, `⊗`, `★`, `⚙`, `⚔`, `⚖`, `📄`, `✓`), and hero cards on `frontend/src/app/page.tsx` with Liquid Glass / Monochrome White `<Icons8Icon />`.
- Migrate `docs/page.tsx`, `api-reference/page.tsx`, `demo/page.tsx`, `features/page.tsx`, `pricing/page.tsx`, `checkout/page.tsx`, `payment/{success,failure}/page.tsx`, `status/page.tsx`, `login/[[...rest]]/page.tsx`, `signup/[[...rest]]/page.tsx`, `subscription/page.tsx`, and clean JSDoc emojis from `components/index.ts`.
- **Verification:** Check zero inline icon `<svg>` or emojis remain in these files; verify `cd frontend; npm run lint`.

## Step 3: Security Consoles, WAAP Command Center & Product App Pages (`defense`, `cyberpentest`, `StrixConsole`, `PentagiConsole`, `projects`, `heatmap`, `agents/*`, `threats/*`, `compliance/*`, `scans/[id]`, etc.)
- Migrate all 6 `lucide-react` pages/consoles (`defense/page.tsx`, `StrixConsole.tsx`, `PentagiConsole.tsx`, `projects/page.tsx` + `GithubIcon`, `heatmap/page.tsx`) to `<Icons8Icon />`.
- Replace every emoji (`🕷️`, `🎯`, `💥`, `🐍`, `🚀`, `🤖`, `🕸`, `👯`, `👁`, `🔧`, `🔗`, `⚡`, `✓`, `✔`, `✕`, `☰`, `❖`, etc.) across `cyberpentest/page.tsx`, `agents/{blue-team,red-team}/page.tsx`, `threats/{dark-web,deepfake,zero-day}/page.tsx`, `compliance/{page,copilot/page}.tsx`, `attack-graph/page.tsx`, `boardroom/page.tsx`, `copilot/page.tsx`, `digital-twin/page.tsx`, `explainability/page.tsx`, `insurance/page.tsx`, `notifications/page.tsx`, `regulations/page.tsx`, `remediation/page.tsx`, `scanner/page.tsx`, `scans/[id]/page.tsx`, `security-telemetry/page.tsx`, `simulator/page.tsx`, and `supply-chain/page.tsx`.
- Remove unused `lucide-react` imports cleanly (keep or uninstall `lucide-react` in `package.json` cleanly once zero imports remain).
- **Verification:** Automated repository scan confirms zero remaining icon `<svg>` (except `GlassSurface.jsx` SVG displacement shader), zero UI emojis, and zero `lucide-react` imports.

## Step 4: Mechanical Audit, Build Verification & Push
- Run `C:\Users\MS\.agents\skills\impeccable\scripts\impeccable.cmd detect --json` on modified targets and resolve any reported UI defects.
- Run `cd frontend; npm run lint` and `cd frontend; npm run build`.
- Write `artifacts/superpowers/review.md` and `artifacts/superpowers/finish.md`, commit cleanly, and push to `origin/main`.
