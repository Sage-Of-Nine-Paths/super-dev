# Sources

This skill is our own text and code. The ideas come from these people and teams.

| From | What we took |
|---|---|
| [Lauren Tan, pstack](https://github.com/cursor/plugins/tree/main/pstack) | a finding needs a run that proves it, benchmark questions, a log of the work, feature maps |
| [Jesse Vincent, Superpowers](https://github.com/obra/superpowers) | see a test fail first, evidence before claims, finish by cleaning up |
| [Supabase, Postgres best practices](https://github.com/openai/plugins/tree/main/plugins/build-web-apps/skills/supabase-best-practices) (MIT), shipped by OpenAI | the PostgreSQL rules of the data expert. Fetched at a fixed commit, read only. |
| [MongoDB, agent skills](https://github.com/mongodb/agent-skills) (Apache-2.0) | ideas for the MongoDB page of our `database` skill. Read only, nothing is installed. |
| [Microsoft, performance antipatterns](https://learn.microsoft.com/en-us/azure/architecture/antipatterns/) | the two opposite mistakes of the architect: many small calls, and data that nobody uses |
| [Anthropic, architecture critic](https://github.com/anthropics/claude-plugins-official) (Apache-2.0) and [system design](https://github.com/anthropics/knowledge-work-plugins) (Apache-2.0) | the question "do we need this?", one use is no reason for a layer. Read only. |
| [Addy Osmani, agent-skills](https://github.com/addyosmani/agent-skills) (MIT) | add to an API, do not change it. One error shape. Read only. |
| [Cloudflare, security-audit](https://github.com/cloudflare/security-audit-skill) (MIT) | the checker is never the finder, name attacker and damage, repeat runs. Fetched at a fixed commit. |
| [Anthropic, security-review](https://github.com/anthropics/claude-code-security-review) (MIT) | attack categories, false-alarm filter. Fetched at a fixed commit. |
| [Anthropic, prompting guide](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) | the prompt checklist |
| [Vercel, Web Interface Guidelines](https://github.com/vercel-labs/web-interface-guidelines) (MIT) | UI rules. Fetched at a fixed commit. |
| [Paul Bakaus, impeccable](https://github.com/pbakaus/impeccable) (Apache-2.0) | design critique, fetched at a fixed commit, and the working-screen rules behind the dashboard. |
| [Hallmark](https://github.com/Nutlope/hallmark) (MIT) and [Anthropic, frontend-design](https://github.com/anthropics/skills) | dashboard layout and chart rules. Read only, nothing is copied. |
| [Dietrich Gebert, ponytail](https://github.com/DietrichGebert/ponytail) (MIT) | the "does this need to exist" order |
| [OpenTelemetry](https://github.com/open-telemetry) (Apache-2.0) | recording each request, query and cache call. Installed as it is. |
| [Microsoft, Playwright test agents](https://playwright.dev/docs/test-agents) | write browser tests, and repair them when the page changes. Ours leaves the test red when the feature is broken |
| [Google, Lighthouse](https://github.com/GoogleChrome/lighthouse) (Apache-2.0) | page speed, size and accessibility checks. Installed as it is. |
| [Google, Lighthouse throttling](https://github.com/GoogleChrome/lighthouse/blob/main/docs/throttling.md) and [Puppeteer](https://github.com/puppeteer/puppeteer) | the values for slow 4G and slow 3G |
| [Stripe, idempotent requests](https://docs.stripe.com/api/idempotent_requests) | after a lost answer, try again with the same key |
| [Anthropic, rattle](https://github.com/anthropics/rattle) | the idea to state what a function promises before and after it runs. It is a research preview, so the skill does not run it. |
| [HTTP Archive](https://almanac.httparchive.org) and [Chrome UX Report](https://developer.chrome.com/docs/crux) | real-world numbers for the product expert's targets |
| [React docs](https://react.dev/learn/you-might-not-need-an-effect) | the list of effect mistakes |
| [Garry Tan, gstack](https://github.com/garrytan/gstack) | worst-case input values, baseline and trend |
| [Hamel Husain and Shreya Shankar, evals-skills](https://github.com/ai-evals-course/evals-skills) | chat test dimensions, one yes-or-no judge per question |
| [Kent C. Dodds, Kody](https://github.com/kentcdodds/kody) | rows read and writes per request as a budget |
| [tear](https://github.com/anomalyco/tear) | generated action orders, plant a bug to prove a test works |
| [Antithesis, Bombadil](https://github.com/antithesishq/bombadil) | seeded random exploring with screenshots |

tear and Bombadil gave ideas only. Both have fewer than 5,000 stars, so the skill does not run them.
