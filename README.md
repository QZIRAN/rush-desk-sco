# Rush Desk

**TL;DR** — Start Monday with one screen for CrunchCo. Call the supplier with the most units still due, find the first shippable lot, and act on a humidity incident. Run `python3 -B scripts/launch.py` from a fresh Linux x64 clone with Docker Compose v2, then open [Rush Desk](http://127.0.0.1:8765). Orders and inventory use the December 11, 2026 close. Weather is an original, reproducible outdoor simulation. This is an evaluation build for InterSystems Supply Chain Orchestrator Community Edition.

**[Watch Sam’s Monday shift on real SCO CE · 81 seconds](https://raw.githubusercontent.com/QZIRAN/rush-desk-sco/main/docs/Rush-Desk-CE.mp4)** · English captions, no audio. Sam checks an overdue order, chooses a lot and handles two humidity incidents. The outdoor weather is simulated. [Recording and verification](https://github.com/QZIRAN/rush-desk-sco/actions/runs/50520721429/job/155885258425).

**Verified on SCO CE 2026.1-1.7.3.** A [fresh Ubuntu 24.04 run](https://github.com/QZIRAN/rush-desk-sco/actions/runs/50518556126/job/155878511509) of [the tested code](https://github.com/QZIRAN/rush-desk-sco/commit/df2b0081984294d1091e73aa346c24eb45c69ba2) passed 23 tests and the full CE walkthrough in 96 seconds on December 19, 2026 UTC. The runner removed the temporary deployment. The localhost link works after installation.

The run checked all six supplier rates and due counts, IRIS lot selection and input errors, the desk HTTP brief, and two distinct SCO issues through closure. The KPI collection returned an unrecognized JSON shape. The checks used each named definition and its actual values. A [second fresh CE run](https://github.com/QZIRAN/rush-desk-sco/actions/runs/50520721429/job/155885258425) passed 29 tests, recorded 19 browser states and confirmed both incidents closed before cleanup.

## Install on a clean machine

1. Use Linux x86-64 with Git, Python 3.10+, Docker Engine and the Compose v2 plugin. Plan for 16 GB RAM and at least 10 GiB free disk. Docker must be running and accessible to your user. The script never runs sudo. Port 8765 on loopback must be free.
2. Allow public downloads from GitHub, the InterSystems Container Registry and Docker Hub. No application key, hosted model, account sign-in or paid service is configured. The two InterSystems images total approximately 1.61 GiB compressed. Allow time for image pulls, database startup, data loading and cube builds.
3. In a fresh directory run the following commands.

```sh
git clone https://github.com/QZIRAN/rush-desk-sco.git
cd rush-desk-sco
docker compose version
python3 -B scripts/launch.py
```

4. Wait for `PASS READY`. Open [http://127.0.0.1:8765](http://127.0.0.1:8765) in a modern browser. The launcher downloads the [official snapshot](https://github.com/isc-chlangle/sc-developer-contest-setup/tree/90f15b90705043aab2cd79092db925acc3604a62) and [gateway configuration](https://github.com/intersystems-community/sco-community-setup-example/tree/6e0119435e209739f59cb325ce68c5f5433b1f76) into ignored `.runtime/`. It loads eight objects needed for this decision flow into a new SC namespace. No contest CSVs are distributed here.
5. For a read-only check of supplier and lot results, run `docker compose exec -T desk python -B app/check.py baseline`. For the full incident test on a **fresh installation**, run `docker compose exec -T desk python -B app/check.py storm` before clicking Next reading. This consumes the replay and writes two evaluation issues. See Reset below to start over.

## Sam's first five minutes

1. **Supplier calls.** Start with Cocoa Ridge Chocolatiers. The expected balance is 4,630 units across eight due orders without receipts. Click the supplier, read the PO and due date to the dispatcher, then click an outstanding item to check what can be picked now. Use the receipt IDs to investigate completed late orders. Open PO units measure outstanding receipts, not a forecast of customer shortages.
2. **Pick the next lot.** Select PART004. Verify the 93-unit pick expires Jan 4. Open **Inspect lots** to see why Jan 1 stays on hold. Select PART006 to compare the 12:46 and 12:48 lots on Jan 10. The earlier one contains 250 units. Select PROD001 to see the no-stock response. Confirm physical labels before picking.
3. **Moisture watch.** Click **Next reading** twice. When the outside reading reaches 81%, inspect door seals and isolate suspect cookies for inspection. Check the SCO issue ID. Advance through 86%, a duplicate, an old 55% observation and 70%. The same incident stays open. At 65% confirm the issue closes. Check product condition separately before release. The final four readings exercise a second incident.

## What runs inside SCO

- **On-time delivery.** [Embedded Python](app/embedded.py) reads SC_Data purchase orders, lines, supply shipments and shipment lines. [The calculation](app/decisions.py) accumulates delivered units per PO line through Friday. For each noncancelled warehouse PO placed and due by that date with positive active lines, the completion day is the first day every line is filled. One order gets one vote. Missing or partially filled due orders remain in the denominator. Receipts after the snapshot and overages on a different line give no credit. Use the requested delivery date because the supplied order has no committed delivery date. Expected totals are 1,006 on time, 229 late and complete, and 32 outstanding out of 1,267 due. Another 243 are outside the denominator.
- **Analytics and Business KPIs.** [RushOrders](iris/RushOrders.cls) projects the order outcomes onto the purchase order cube. [RushOnTime](app/sco.py) filters to due orders and averages one 100 or 0 score per PO, expanded by supplier. RushDueOrders counts that same population independently. The dashboard checks all six denominators exactly and all six rates against PO detail within 0.06 percentage points before rendering. Missing, extra, duplicate or non-finite values stop the decision. The overall percentage uses the total numerator and denominator. [RushWeather](iris/RushWeather.cls) exposes the accepted location reading. RushOutsideRH reads the warehouse measure. The dashboard checks the returned value against the accepted observation.
- **IRIS REST.** [Rush.Api](iris/Api.cls) implements `GET /rush/lots?item=PART004` on the private gateway. The installer reads SC_Data.ProductInventory into a protected snapshot in the SC namespace. IRIS evaluates lot eligibility on each request. The loopback desk also checks the official SCO inventory API for the 120-row snapshot population and matches the requested item's positive balances by UID, available quantity and full expiry time (day only for a date-only response). A mismatch blocks the pick with HTTP 503. The service account needs no direct SQL grants on SC_Data. Inventory UID serves as lot number because the CSV has no separate lot number. Only positive unreserved units at LOC-WARE-001 qualify. Expiry must be after Jan 1, 2027 in warehouse calendar days. Sort by full expiration timestamp, lot, then inventory UID. A date-only projection can recover the source time for a matching UID and identical date. A changed date always takes precedence.
- **Data integration and issues.** IRIS pulls the next [external station observation](app/weather.py) over private HTTP on demand. Both the event and evaluation clock belong to the replay. A missing, future, duplicate, out-of-order or over-30-minute-old reading cannot clear the alert. UTC observation times support up to six fractional digits. The location threshold is a demonstration policy. An accepted value ≥75% opens an incident. Only ≤65% closes it. [The controller](app/sco.py) checks the KPI, writes via the SCO Data API, and closes via the SCO analytics API. It reconciles by deterministic episode UID before advancing. Built-in per-record issue creation is disabled to avoid duplicate tickets. The feed represents outdoor risk and makes no claim to measure indoor humidity.
- **Scope.** This is one fixed snapshot, one location, one desk process and a finite external replay. Rebuild after changing source data. Only the desk is published, on loopback. Keep the evaluation environment private. The app uses a fresh in-container service identity with the two built-in [SC data and analytics API roles](https://docs.intersystems.com/supplychain20261/csp/docbook/DocBook.UI.Page.cls?KEY=SCINTRO_roles). No existing users or roles are changed. The password-protected /rush application also requires SC_Data_API. The generated credential is delivered over stdin and held on a private RAM-backed filesystem in the desk container. The account has a two-day evaluation window. Reinstall after a container restart or expiry.

## API and tests

```sh
curl -i 'http://127.0.0.1:8765/api/lots?item=PART006'
curl -i 'http://127.0.0.1:8765/api/lots?item=PROD001'
curl -i 'http://127.0.0.1:8765/api/lots?item=BAD!'
curl -i 'http://127.0.0.1:8765/api/weather'
```

A successful lookup returns `pick`, `lots`, `totals`, `asOf`, `warehouse`, `unit` and `expiresAfter`. No fallback shipment is suggested. Missing, repeated or malformed item parameters return 400. An unknown item, absent stock and no qualifying lot return distinct 404 codes (`unknown_item`, `out_of_stock`, `no_eligible_lot`). An unavailable SCO check stops the desk with 503.

For local policy tests without Docker, including an independent SQLite reconciliation of each supplier, run the following. Without RUSH_DATA the snapshot test is skipped.

```sh
python3 -B scripts/launch.py --data-only
RUSH_DATA=.runtime/data python3 -B -m unittest discover -s tests -v
```

## Diagnostics and reset

- **Input or pull failure** — check the download hosts, disk, CPU architecture, Docker access and the pinned versions in [Compose](compose.yaml). Do not supply personal credentials to the script.
- **IRIS bootstrap** — the last printed stage identifies namespace readiness, compilation, web application creation or data loading. A failed launch tears down the newly created containers. The public checks print only bounded diagnostics. A 401 or 403 stops the access check immediately. Do not try alternative passwords or weaken application authentication.
- **LOTS / FEED / KPI / BRIEF** — check the private gateway and lot assertions, successful weather ingestion, KPI readback and snapshot totals in that order. No fallback fixture is served when SCO is unavailable.
- **Reset** — run `docker compose down -v` from this project. This discards the project's CE data and issues. Start again with `python3 -B scripts/launch.py`. For complete cleanup also remove this clone's ignored `.runtime/` after stopping. Do not reuse the project name for a different deployment.

## Bonus Table

| Bonus Title | Proof | Added |
| --- | --- | --- |
| Build Your Own Dataset | [Original 12-observation weather extension](https://github.com/QZIRAN/rush-desk-sco/blob/df2b0081984294d1091e73aa346c24eb45c69ba2/app/weather.py) · [external ingestion](https://github.com/QZIRAN/rush-desk-sco/blob/df2b0081984294d1091e73aa346c24eb45c69ba2/app/embedded.py) · [two verified incidents](https://github.com/QZIRAN/rush-desk-sco/actions/runs/50518556126/job/155878511509) | + |
| Business Intelligence Visualization | | |
| Embedded Python | [IRIS entry point](https://github.com/QZIRAN/rush-desk-sco/blob/df2b0081984294d1091e73aa346c24eb45c69ba2/iris/State.cls) · [receipt and lot decisions](https://github.com/QZIRAN/rush-desk-sco/blob/df2b0081984294d1091e73aa346c24eb45c69ba2/app/decisions.py) · [CE verification](https://github.com/QZIRAN/rush-desk-sco/actions/runs/50518556126/job/155878511509) | + |
| Docker Container Usage | [Compose](https://github.com/QZIRAN/rush-desk-sco/blob/df2b0081984294d1091e73aa346c24eb45c69ba2/compose.yaml) · [installer](https://github.com/QZIRAN/rush-desk-sco/blob/df2b0081984294d1091e73aa346c24eb45c69ba2/scripts/launch.py) · [clean run and teardown](https://github.com/QZIRAN/rush-desk-sco/actions/runs/50518556126/job/155878511509) | + |
| IPM Package Deployment | | |
| Online Demo | | |
| Implement an InterSystems Community Idea | | |
| Find a Bug in Supply Chain Orchestrator | | |
| Complete the Survey | | |
| First Article on Developer Community | | |
| Second Article on Developer Community | | |
| Video | [Monday morning on SCO CE · 81 seconds](https://raw.githubusercontent.com/QZIRAN/rush-desk-sco/main/docs/Rush-Desk-CE.mp4) · [real application with a simulated outdoor feed](https://github.com/QZIRAN/rush-desk-sco/actions/runs/50520721429/job/155885258425) | + |

Only the four rows marked + are submitted for review. The custom HTML dashboard has no external BI bonus claim.

## Provenance

OpenAI Codex autonomously designed and implemented this application and prepared the tests and documentation under the entrant's direction. The project uses the [organizer's challenge](https://community.intersystems.com/post/intersystems-programming-contest-holiday-rush-supply-chain), supplied materials and official product interfaces. The new code is [MIT licensed](LICENSE). InterSystems products, starter materials and contest data retain their own terms. CE is used for development and evaluation only.
