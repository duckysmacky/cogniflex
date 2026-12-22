# frontend/AGENTS.md

Cogniflex website: landing page and manual analysis. Only an empty Vite app exists so far - no API
integration, no Docker setup. Read the root `AGENTS.md` first.

## Commands

```bash
cd frontend
nvm use                 # Node 24
yarn install            # yarn v1 only, never npm/pnpm
yarn dev                # Vite dev server
yarn build              # type check + dist/
yarn lint               # yarn lint:fix to autofix
yarn format             # yarn format:check to verify only
yarn ts:check           # type check only
```

## Rules

- The stack is not settled. Ask before adding UI frameworks, state managers, routers or CSS libraries;
  prefer what `extension/` already uses (Tailwind, axios, zustand, react-hook-form + zod).
- All HTTP goes through `src/api/`, with loading and error states handled. Keep types in sync with the
  backend DTOs.
- Only `VITE_`-prefixed env vars reach the browser, and they are public - never put secrets there.
- Show confidence with every verdict, never present it as a definitive claim.
- User-facing text is in English and Russian. Markup is accessible: semantic elements, labels, `alt`.
- Strict TypeScript: no `any`, no `@ts-ignore`, no unsafe non-null `!`.
- The React Compiler handles memoization: no `useMemo` / `useCallback` / `memo` without a measured reason.
- Do not edit the Vite/TS/ESLint/Prettier configs unless the task is about tooling.

## Checks before pushing

`yarn lint && yarn format:check && yarn build` must pass.

