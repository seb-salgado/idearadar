# IdeaRadar

An agent that reads App Store reviews across competing apps, finds unmet needs and ranks them by business potential.

**[Live demo](https://idearadar.sebsalgado.com)**. No setup, no API key.

![IdeaRadar's findings table](docs/screenshot.png)

## Why

You know what the world needs right now? Another vibe-coded dashboard.

I mostly design consumer mobile apps, so this was my playground to work with dense UI, data visualization, agentic workflows and LLM evals.

I asked ChatGPT to do the same job and it did slightly better, but this project was still worth it.

## What to look at

- **Findings:** every unmet need, ranked. Open one to see the reviews behind it.
- **Insights:** charts that show which needs repeat across apps.
- **Activity:** what the agent did in each run.
- **Chat:** ask for a watchlist, approve the cost, watch it run.

## How it works

```mermaid
flowchart LR
  A[You pick apps<br>in the chat] --> B[Agent collects<br>App Store reviews]
  B --> C[Claude removes bugs,<br>pricing and support]
  C --> D[Claude groups the rest<br>into unmet needs]
  D --> E[Each need<br>gets a score]
  E --> F[Agent suggests<br>apps to add]
  F -.-> A
```

Python and SQLite do the work. Next.js shows it. [Evals](evals/README.md) check that prompt changes make the findings better.

## Run it

You need Python, Node and an [Anthropic API key](https://console.anthropic.com).

1. Copy `.env.example` to `.env` and add your key.
2. Run `./start.sh`
3. Open http://localhost:3000

Each run costs money. The app shows the price first.

No key? Run the demo instead: `cd frontend && npm install && NEXT_PUBLIC_DEMO=1 npm run dev`

## Credits

The interface is built with [Fluid Functionalism](https://www.fluidfunctionalism.com) by [Micka](https://micka.design). An absolute joy to work with.

[MIT license](LICENSE)
