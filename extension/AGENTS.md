# extension/AGENTS.md

Chrome extension (Manifest V3), the main Cogniflex client: highlights likely AI-generated text and
images on any page and offers manual analysis in the popup. Read the root `AGENTS.md` first.

## Commands

```bash
cd extension
nvm use                 # Node 24
yarn install            # yarn v1 only, never npm/pnpm
yarn start              # dev build with HMR; load dist/ as an unpacked extension
yarn build              # dist/ + release/cogniflex-extension-<version>.zip
yarn lint               # yarn lint:fix to autofix
yarn format             # yarn format:check to verify only
yarn ts:check           # type check only; yarn build does not check types
```

- Env is read from the repo root. `VITE_API_BASE_URL` sets the default server at build time. Everything
  with the `VITE_` prefix is bundled and public - never put secrets there.

## Layout

- `manifest.config.ts` - manifest; the version comes from `package.json`
- `src/background.ts` - service worker: receives messages and performs API calls
- `src/content.ts` - content script: finds text blocks and media, requests analysis, renders highlights and tooltips
- `src/main.tsx`, `src/App.tsx` - popup; screens in `src/sections/` (`analyze`, `settings`)
- `src/api/` - axios instance, endpoints, response types; `proxy/` for content script -> background calls
- `src/stores/settings/` - settings persisted to `chrome.storage` (page detection toggle, minimum text
  length, language, server address)
- `src/i18n/` - `en.ts` (source of the `Dictionary` type) and `ru.ts`
- `src/components/`, `src/entities/`, `src/types/`, `src/utils/`

New files are `kebab-case`; import through the `@/` alias and folder `index.ts` barrels.

## Rules

- All HTTP goes through `src/api/`. The content script reaches the backend only via `apiProxyRequest`.
  A new endpoint gets a method in `api.ts` and an entry in `API_PROXY_METHODS_MAP`.
- The server address is a user setting (`serverUrl`), read on every request. Never hardcode it elsewhere.
- Keep `src/api/types.ts` in sync with the backend DTOs.
- Every user-facing string goes into **both** `i18n/en.ts` and `i18n/ru.ts`.
- The content script runs on every page: keep it light, debounce analysis, never break page layout or
  scripts, and prefix every DOM attribute and id with `cogniflex`.
- Send only content the user's settings allow. Do not add manifest or host permissions without asking.
- Show confidence with every verdict, never present it as a definitive claim.
- Strict TypeScript: no new `any`, no `@ts-ignore`, no unsafe non-null `!`.
- The React Compiler handles memoization: no `useMemo` / `useCallback` / `memo` without a measured reason.
- Style with Tailwind; merge conditional classes with `tailwind-merge`.
- Do not edit the Vite/TS/ESLint/Prettier configs or the manifest unless the task is about them.

## Checks before pushing

`yarn lint && yarn format:check && yarn ts:check && yarn build` must pass. Load `dist/` in Chrome and
check the popup and an affected page.
