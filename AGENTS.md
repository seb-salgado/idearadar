# IdeaRadar

An agent that reads App Store reviews, finds unmet needs with Claude and ranks them. A side project, not a business.

## How a run works

1. `backend/appstore_scraper.py` fetches recent reviews for a watchlist's apps.
2. `backend/analyzer.py` sorts them into themes, drops bugs, pricing and support, and writes findings.
3. `backend/matcher.py` groups findings that are the same need, across apps and runs, and scores them.
4. `backend/storage.py` saves it all to SQLite.

`backend/agent.py` runs those steps, `backend/scheduler.py` repeats them, `backend/chat.py` is the assistant and `backend/api.py` serves the frontend. The scoring rules are in `backend/prompts/opportunity_rubric.md`.

## Commands

```bash
uvicorn backend.api:app --reload      # API on :8000
cd frontend && npm run dev            # app on :3000
pytest tests/                         # backend tests, no API calls
cd frontend && npm test               # frontend and design rule tests
python -m backend.export_demo         # save ideas.db as the demo's files
```

Runs and evals call Claude and cost money. Tests don't.

## The demo

`NEXT_PUBLIC_DEMO=1` runs the frontend with no server: `lib/demo/server.ts` answers `lib/api.ts` from `public/demo/*.json`. A new API route needs an answer there too.

## Rules

- **Words:** users see "watchlist", the code says `loop`.
- **Prompts:** measure a change with an eval (`evals/README.md`) before keeping it.
- **Next.js 16:** read `node_modules/next/dist/docs/` before using an API from memory.

## UI

Fluid Functionalism is the design system. `npm test` enforces most of this.

- Every tag is `<Badge>`. It sets its own weight and case.
- Text is two colors, `text-foreground` and `text-muted-foreground`, and never heavier than medium. A potential tag's text takes its own hue.
- Type comes from `typeClass(role)` in `lib/type-scale.ts`, focus rings from `lib/focus-ring.ts`.
- Icons are Tabler at stroke 1.75, in every state.
- Potential has one color per level, Very High to Very Low: blue, green, amber, clay, gray. They're `--tag-*` in `app/colors.css`.
- Corners: 4 links, 6 chart blocks and counts, 8 controls and rows, 12 popups and cards.
- Hover is `--hover`. Pressed, open and selected are `--active`.
- Reinstalling a Fluid component overwrites local changes. Run `npm test` after.
