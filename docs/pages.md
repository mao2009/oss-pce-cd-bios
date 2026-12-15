# GitHub Pages community site

Sources: [English](../site/index.html), [Japanese](../site/ja/index.html), [shared CSS](../site/assets/styles.css).

The site is static HTML/CSS and an original SVG mark. It includes no client-side JavaScript, tracking, external fonts or proprietary firmware/CD content.

## Publish

1. Review and merge the dedicated Pages PR into main, once checks pass. The Pages workflow validates pull requests; it does not deploy them.
2. In repository **Settings → Pages → Build and deployment**, a maintainer must choose **GitHub Actions** as the Source. This is repository state and cannot be assumed to be enabled by the PR.
3. The workflow in .github/workflows/pages.yml publishes only the site directory, following a relevant main push or manual workflow_dispatch on main. It gives deployment permissions only to the main-only deploy job.
4. Restrict the github-pages environment to the protected main branch and verify the initial deployment run.

Expected address **after deployment succeeds**, not a claim that it is live now: https://mao2009.github.io/oss-pce-cd-bios/ (Japanese: https://mao2009.github.io/oss-pce-cd-bios/ja/).

## Check locally

Run:

    python3 tools/check_pages.py

This checks both languages, section anchors, local assets, canonical URLs, reciprocal hreflang, Open Graph metadata, JSON-LD, sitemap entries, factual AI summary and evidence disclaimers using only Python's standard library. In addition, open both pages in a browser and inspect desktop and narrow mobile layouts, keyboard focus, contrast, reduced-motion mode and screen-reader reading order. Automated checks cannot replace a visual accessibility review.

## Project link cards

Both language pages contain four full-card links to the source repository, dated implementation status, roadmap and contribution guide. The links use shared CSS, not runtime OGP requests or JavaScript. `tools/check_pages.py` verifies their destinations and order in both languages. They do not claim real-time progress or firmware compatibility.

## Localized SNS sharing

Both the English and Japanese hero areas provide static links for **X, Bluesky, Facebook and LINE**. The links open the provider's share composer in a new tab; they never publish automatically. No JavaScript, external SDK, cookies or tracking calls are added by the site.

- English links share the English canonical URL (`https://mao2009.github.io/oss-pce-cd-bios/`) with an English, development-only description.
- Japanese links share the Japanese canonical URL (`https://mao2009.github.io/oss-pce-cd-bios/ja/`) with a Japanese, development-only description.
- X and LINE receive localized text and a URL; Bluesky receives both in its compose-text parameter; Facebook receives the localized canonical URL. A visitor decides whether to post.
- The same shared CSS styles both pages and keeps touch targets at least 44px high. The standard keyboard focus and reduced-motion rules remain in effect.
- `tools/check_pages.py` verifies all eight external links, encoded messages, canonical URLs, accessibility labels, and `noopener noreferrer` protections. Actual SNS composer behavior and mobile rendering require manual browser verification.

## Editorial conventions

- The public figures distinguish this revision from dated historical snapshots. Historical main f90c16b (2026-10-22, after PR #495) had 9/81 DEV implementations and 72 stubs. Historical main 2954e90 (2026-10-28, after merged PR #522 and #527) had 13/81 DEV implementations and 68 stubs. Historical main 5a8dc5a (2026-11-06, after merged PR #524) had 14/81 DEV implementations and 67 nonreturning stubs. Historical main 233bd189 (2026-12-01) has 22/81 DEV implementations and 59 nonreturning stubs; Snapshot: main `d00af136` (2026-12-10). This revision has 28/81 DEV implementations and 53 nonreturning stubs (EX_SPRON $30 and EX_SPROFF $31 are new here; EX_BGOFF $2F and EX_DSPON $32 were already on main; EX_DSPOFF $33 is the linked OVERRIDES_HI override). Owner-approved DEV_CALLABLE: 0; reference ABI VERIFIED: 0/81; reference JSR permitted: 0/81; verified BIOS-mediated CD program boots: 0. These counts do not establish retail-game compatibility. These are not percentages of commercial-game compatibility, current test counts, approved reference-BIOS ABI or firmware release readiness. Neither signed diagnostic evidence nor a CD sector-read experiment is a retail compatibility test.
- When evidence changes, synchronize both Pages languages, llms.txt, both README languages, the overview SVG, docs/status.md, docs/roadmap.md, docs/architecture.md, docs/api-inventory.md, docs/building.md, docs/testing.md, docs/system-card-rom.md, docs/readme-visuals.md, docs/README.md, and the associated ledger-derived checks. Ledger snapshots: 22/81 DEV and 59 stubs on historical main `233bd189` (2026-12-01). Snapshot: main `d00af136` (2026-12-10): 27/81 DEV and 54 stubs. This revision is 28/81 DEV and 53 stubs. Preserve explicitly dated historical evidence. The 2026-10-20 note records earlier safety/evidence changes. The 2026-10-22 note records #480 DEV-only MA_DIV16U and #481 synthetic stack experiment; it is **not** approval of a production safety guard. #475/#477 are merged as evidence only, #502/#506 are merged as a DEV-only internal path, and the reference ROM SHA-256 identity (#476) remains unresolved. `tests/host/test_public_docs_current.py` fails when these public figures or PR states drift.
- Do not insert unverified contributor identities, private ROMs, game data, disassembly, local paths, uploaded media, or other copyrighted/proprietary source material. Use actual Issues and the existing CONTRIBUTING.md and provenance policies as the route into collaboration.

## Search and AI discoverability

- English canonical: https://mao2009.github.io/oss-pce-cd-bios/
- Japanese canonical: https://mao2009.github.io/oss-pce-cd-bios/ja/
- Both pages include reciprocal en/ja/x-default hreflang, descriptive titles/meta descriptions, Open Graph metadata and a strictly factual SoftwareSourceCode/WebSite/WebPage JSON-LD graph. The structured data never claims a completed release or verified commercial compatibility.
- site/sitemap.xml lists **both** canonical language URLs and reciprocal language alternates. After successful deployment, add the **URL-prefix property** for the deployed project URL to Google Search Console (complete verification as instructed by the service), and submit https://mao2009.github.io/oss-pce-cd-bios/sitemap.xml there. Optionally register with Bing Webmaster Tools. Registration and indexing are NOT automatically done by a PR.
- site/llms.txt is a **voluntary, dated context document** linking to source-of-truth GitHub references for LLM tools that choose to fetch it. There is no broadly guaranteed llms.txt crawler behavior, and neither Google Search nor AI Overviews requires such a file.
- The public bilingual FAQ contains user-visible, evidence-linked explanations of what is implemented and what remains untested. Human-readable HTML remains primary; keep structured data aligned with those visible facts.
- Do not add a project-root robots.txt while hosted below a GitHub Pages project path and claim it controls crawlers for that project: the Robots Exclusion Protocol is scoped to the **origin root** (https://mao2009.github.io/robots.txt), not the /oss-pce-cd-bios/ subdirectory. Standard public GitHub Pages crawl policy applies. This PR does not control the origin-root robots settings.
- Update both languages, sitemap URLs, JSON-LD and optional AI summary together if the canonical domain, actual release eligibility, target scope or tested progress changes. Avoid any private ROM/ISO data in the site or metadata.
- Search ranking, search indexing, AI retrieval, answer citations and when they happen cannot be guaranteed by SEO markup. Measure real visibility only after deployment and verified Search Console access.

Primary guidance: [Google Search Central — AI features and your website](https://developers.google.com/search/docs/appearance/ai-features), [multilingual pages](https://developers.google.com/search/docs/specialty/international/localized-versions), [canonicalization](https://developers.google.com/search/docs/crawling-indexing/consolidate-duplicate-urls).

## History

- 2026-10-22 report: 8/81 DEV implementations. Earlier 6/81 and 7/81 reports likewise. Dated history, not current main.
