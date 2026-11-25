# shared — API contract

The single place where the app ↔ engine contract lives.

- Source of truth for shapes: Pydantic models in `engine/streamcut_engine/schemas/`.
- `openapi.json` — exported contract (committed).
- `src/api.gen.ts` — TS types generated from it (committed, do not edit).
- `src/index.ts` — friendly aliases; the app imports only from `@streamcut/shared`.

After changing any schema or route: `npm run contract`, then commit `shared/`.
`npm test` fails if these files are stale.
