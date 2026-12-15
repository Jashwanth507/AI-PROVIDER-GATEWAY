# Frontend (React + TypeScript dashboards)

Vite + React 18 + TypeScript (strict) + Tailwind + shadcn-style UI + React
Router + TanStack Query + Recharts + sonner.

## Scripts

```powershell
npm install
copy .env.example .env      # VITE_API_BASE_URL=http://127.0.0.1:8000
npm run dev                # http://localhost:5173
npm run lint
npm run typecheck
npm test                   # Vitest (unit)
npm run e2e                # Playwright (needs: npx playwright install chromium)
npm run build
```

## Auth model

- Dashboard JWT (memory + sessionStorage reload fallback) for `/auth/*`,
  `/api-keys` and `/admin/*`.
- Gateway API key (memory only, entered once per session) for every `/v1/*`
  call: wallet, models, playground, billing, request inspection.

## API types

`src/api/types.ts` is generated from `openapi.json`:

```powershell
npx openapi-typescript openapi.json -o src/api/types.ts
```

The full contract lives in `../docs/frontend-api-contract.md`.

## Deployment

- Static hosting: `vercel.json` (SPA rewrites).
- Container: `Dockerfile` (multi-stage build → nginx) + `nginx.conf`.
