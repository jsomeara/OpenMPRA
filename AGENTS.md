# OpenMPRA development guide

## Product and source of truth

Build a practical public research interface in Nuxt 4, Vue 3, TypeScript, and Tailwind CSS 4. `DATABASE.md` defines the upstream filesystem database; preserve its identifiers, null values, controlled vocabularies, and scientific meaning. Never substitute synthetic records for live data or infer unreported biology. Curation is performed upstream, not in this app.

## Architecture

- `app/`: Nuxt pages, reusable Vue components, styles, and citation dialog. The homepage is the only search page; there is no export workflow.
- `server/api/v1/`: public read-only metadata, row, processed CSV, and raw-file/ZIP endpoints. `server/api/catalog.get.ts` is an internal UI endpoint, not part of the public API contract.
- `server/lib/catalog-sync.mjs`: shared indexer used by startup/periodic refresh and the CLI.
- `server/plugins/catalog-refresh.ts`: background refresh; never overlap runs in one process.
- `server/utils/`: catalog lookup, private upstream access, CSV streaming and filtering.
- `shared/`: metadata types and pure catalog filtering helpers.
- `ops/`: user-systemd deployment, isolated release builds, health probes, and automatic rollback. Keep the launcher bound to loopback and persistent catalogs outside release directories. Run `python3 -m unittest discover -s ops/tests` when changing deployment behavior.
- `data/catalog.json`: generated runtime snapshot, ignored by Git. Never put raw data in `public/`.

The browser must never fetch the database origin. Keep `NUXT_DATABASE_URL` and the catalog path private in server runtime config. All file access must resolve exact studies, experiments, and file manifests before fetching. Reject traversal, redirects, arbitrary URLs, and unlisted paths. Stream large files and raw ZIPs; do not load whole tables into memory. Cancel upstream reads on client disconnect. Keep scan/download concurrency and time limits bounded. Study full text is internal and must never have a public download endpoint.

## Index refresh contract

Refresh at server startup and every `NUXT_CATALOG_REFRESH_SECONDS` (default 900; minimum 60). Index only finalized study IDs matching the spec. Validate parent/child IDs. Publish a complete snapshot via atomic rename only after all finalized records are read successfully. Preserve the last good snapshot on failure and report failures in server logs. An index timestamp is not a source-data update timestamp; do not display it as a database update date or use it as sitemap lastmod. Successful full scans remove records no longer present or finalized. The filesystem server should publish edits atomically or temporarily remove `finalized` while changing a study. Never cache catalog-derived records indefinitely.

## Research UX

Use shareable URL parameters for search, facets, and table filters. Combine facets within one experiment, not across unrelated experiments in the same study. Processed table schemas are not standardized; state this on each experiment page. Call table.csv a processed table, never an original/raw table. Show source citations, QC, and curation notes. Provide custom column-header tooltips on hover/focus while preserving the separate column dictionary. Raw ZIP downloads contain all retained raw files and preserve subfolders. No experiment export selections or filtered CSV export feature.

Maintain the quiet green/ivory visual system with self-hosted Nebula Sans everywhere, including table cells and code examples. Font files and their OFL license live in public/fonts. The logo is plain OpenMPRA text with no icon or terminal dot. Use plain research-oriented language: call this a database, not an atlas; avoid marketing slogans and repeated curated badges. The About page should describe candidate-paper flagging and AI-agent study packaging without claiming an unverified manual review process. Database citations credit John S. O'Meara and are maintained in shared/citations.ts, with plain text, BibTeX, RIS, and CSL-JSON formats and an access date. Do not invent a paper, DOI, or publication date. GitHub: https://github.com/jsomeara/OpenMPRA/.

## Public API and SEO

The canonical origin is https://mpra.johnomeara.com (shared/site.ts). Keep Nuxt SSR enabled, page-specific title/description and social metadata, canonical URLs, robots.txt, and the dynamic study/experiment sitemap. Query variants are noindex/follow with the clean path canonical; API responses are noindex. Never invent source edit dates. Document the public /api/v1/ interface in app/pages/api-docs.vue and shared/api-contract.ts; the latter serves OpenAPI 3.1 at /api/v1/openapi.json. Keep schemas, examples, error codes, filters, and pagination consistent with the handlers. Unknown biological values stay null; table cells stay strings.

## Development and validation

Use Node 22+ (Node 24 recommended), npm, and the committed lockfile. `npm ci`, `npm run dev`, `npm run typecheck`, `npm test`, and `npm run build` are the core commands. `npm run sync` performs a manual full refresh. Environment variables configure the source and snapshot path; see `.env.example` and README. Production is a long-running Node server with a writable persistent data directory and private-network access to the source.

Test consequential changes: CSV quoting/newlines, numeric missing values, same-experiment facet matching, API pagination, traversal rejection, raw ZIP integrity, atomic refresh, additions/edits/removals, and failed-refresh retention. Validate a production build and representative real record/API responses, including Googlebot SSR, canonical/meta tags, sitemap, and favicon/font assets. Do not modify the upstream database. Preserve unrelated user changes. Do not add public mutation/admin endpoints without explicit scope.
