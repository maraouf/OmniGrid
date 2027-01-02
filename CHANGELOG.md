# Changelog

All notable changes to OmniGrid land here. Format adheres to
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project
follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Cadence (see `docs/RELEASE_PROCESS.md` for the full release runbook):

- **`PATCH`** — CI bumps automatically on every successful deploy (one per shipped TODO item). The accumulating count between releases is the "is it time to cut a release" signal.
- **`MINOR`** — manually cut. When a batch of PATCH-shipped items feels release-worthy, `MINOR` is hand-edited on the server (which resets `PATCH` to `0`) and a new `[X.Y.0]` section is written here listing the items that landed since the last MINOR.
- **`MAJOR`** — breaking changes only (DB migrations that aren't forward-compatible, env-var renames, `/api` contract breakage). Migration notes ship alongside the release in `notes/MIGRATIONS.md`.

Categories per release follow Keep a Changelog:

- **Added** — new features.
- **Changed** — changes in existing functionality.
- **Deprecated** — features marked for removal in a future release.
- **Removed** — features that were dropped this release.
- **Fixed** — bug fixes.
- **Security** — fixes for vulnerabilities.
- **Internal** — refactors, doc work, build / CI changes that don't touch user-facing behaviour. (Non-standard but useful for a homelab tool where most work is internal.)

## [Unreleased]

Items shipped to the live deploy via the daily PATCH cadence that are
not yet rolled into a tagged `MINOR` release. The next MINOR cut renames
this whole block to `[X.Y.0]` and adds a fresh empty `[Unreleased]` above.

### Added

- **Chaptarr.** The book manager that continues Readarr is an app of its own: authors, missing books, downloads, library growth and free disk space, with e-books and audiobooks counted apart. Its releases are in the release calendar, and the assistant and Telegram can look up, add, search for and remove authors. A new author gets the folder and profiles Chaptarr itself uses for each format.
- **Apache.** An app template for the Apache web server on ports 80 and 443, with its icon.
- **Your Forgejo contributions.** Forgejo's details show the last 12 months as a calendar with a square per day, and a large Forgejo card on a board shows it too. Point at a day for its date and number. The shades are spread over your active days, so one very busy day doesn't make all the others look alike. Months and days are in the language you chose for OmniGrid.
- **A new phone layout.** The header takes one row instead of up to half the screen, and the pages sit in a tab bar at the bottom with their update and problem counts. Stacks, Services and History are lists you can read without scrolling sideways, one search button in the header searches whichever page you are on, and sorting, grouping and export are behind an options button. Refresh, theme and language are in the account menu, notifications open full screen, and text is slightly larger. Tablets and desktops look as before.
- **OmniGrid asks before you lose unsaved changes.** Moving to another admin tab or page with edits you haven't saved now offers **Save and leave**, **Discard changes** or **Stay here**, and a dot in the Admin menu marks a tab with unsaved edits. Reloading or closing the browser tab asks too, for every admin form and your profile.
- **One line says why a list is shorter than usual.** Stacks, Services, Nodes, Hosts, Apps and History show the active filters above the list with how many rows are left. Remove one with its ✕, or all of them with **Clear filters**.
- **History is grouped by day.** Each day has a heading with its number of entries, updates and failures, counted over the whole day even when the page shows part of it.
- **Mark all notifications of one type as read.** Notification types also have readable names, such as "Host sampling paused" instead of `host_paused`.
- **Turn port scan off per host, or for many at once.** Each host in Admin → Hosts has a **Port scan** switch; until now nothing in the app could turn it off for one device. The **Port scan failing** filter lists the devices whose last scan failed, and **Change many…** turns port scan off for everything listed.
- **A colour key on Hosts.** **Colour key** beside the sort box explains the status dots, faded values, bar colours and trend arrows.
- **Routers and other ping-only devices now show how long they have been reachable.** Hosts watched only by Ping and the HTTP probe, such as routers and fibre ONTs, never report an uptime of their own, so the Hosts uptime column showed "—" for them. It now shows how long the host has answered its probes without a break. The value is dimmed, and hovering over it explains that it is reachability, not device uptime: a reboot that happens between two checks won't show. If the history kept (a week by default) doesn't go back to the last outage, it reads "≥ 7d" rather than guessing. For HTTP-only hosts, any answer counts, even an error page; only a failed connection counts as down. The host drawer shows the same value as "Reachable for". Hosts that report a real uptime are unchanged, and sorting by uptime takes both into account. Working the value out reads a week of probe history; that now happens in the background, so it no longer holds up every other page for a fraction of a second every few minutes.
- **Dark-theme Alienware, Bose and Motorola icons.** These logos are black and disappeared on the dark theme. The dark theme now uses reversed versions automatically: white Alienware and Bose marks, and a white Motorola wordmark and badge with a black "M".
- **An icon for the upsmon UPS monitor.** The upsmon stack and its services (such as `upsmon_hub`) now show the app's own lightning-bolt icon.
- **An Armbian icon.** Hosts running Armbian show Armbian's red "A", the small mark Armbian itself uses for menu icons (the full logo, a dark chip with small lettering, drew as a dark square at row size). It is picked up from a host's name, id or asset name even when that also mentions a UPS — so a board named "Orange Pi Zero … Armbian Roof UPS" shows Armbian, not the UPS icon — and "Armbian (Debian 12)" gets Armbian rather than the Debian swirl.
- **A stack redeploy now tells you when it would change what is running.** Redeploying applies the copy of the stack saved in Portainer. When a stack is deployed from a repository and that saved copy was never updated, the redeploy quietly puts the older definition back — a service lost its start-up install step that way and began crashing, with nothing in the confirm dialog to say so. Before the stack update and the drawer's "Redeploy stack" button, OmniGrid now compares the saved file with the live services and lists what would differ: a service's image, its command or entrypoint, and any service that would be created or (because the update prunes) removed. Values that come from the stack's environment are left out rather than guessed at, and a check that can't run never blocks the update.
- **The service drawer shows the command a service runs.** Until now the only way to see it was `docker service inspect` on the manager. Credentials passed inline (`--password=…`, `API_TOKEN=…`) are masked.
- **A stack service with no network no longer reads as healthy.** After a stale overlay network was removed, a whole stack kept showing `1/1`, healthy and up to date while every service in it was attached to no network at all — nothing could reach anything and the public site returned 502. Such a service now shows as degraded, and its drawer says what is wrong and offers **Redeploy stack to restore its network**, which runs the normal stack update so Swarm recreates the network and re-attaches each service. Services outside a stack are not affected.
- **Single sign-on users now get their profile picture from the provider.** OmniGrid never asked for it, so SSO accounts always showed initials. On sign-in it now reads the provider's `picture` (from the ID token, or the userinfo endpoint when the token has none) and stores it as the avatar. A picture you uploaded yourself is never replaced, and a missing or unusable picture is logged and skipped without affecting the sign-in. The provider must grant the `profile` scope.
- **Choose which hostnames show each SSO provider's sign-in button (Admin → OIDC / SSO).** Until now a provider's button appeared only on the host of its saved redirect URI, so a provider registered for both an internal and an external address was offered on one of them. Each provider now has a "Show the sign-in button on these hostnames" field: blank keeps the automatic behaviour, a list (or `*`) shows it on exactly those hosts, and the callback follows the host the user signed in from, so both domains round-trip to themselves. Add each domain's callback URL to the provider's allowlist.
- **Get a stuck service back by running an image that's already on its node — while the new one keeps downloading.** When an update is stuck downloading its new image, the service drawer's new **Run an image that's already on the node** lists the images for that service still on its node, newest first, with when each was built, its size, and when the service last ran it. **Run this one** switches the service to it straight away — nothing to download, so it takes seconds — and waits to confirm it's actually running. The existing *Roll back to previous version* couldn't do this: Swarm keeps only one previous version, and after an update plus a restart that "previous" is already the new, still-downloading image. By default the new version **keeps downloading in the background** (switching away would otherwise cancel it): the row shows *Downloading new version*, you're notified when it's ready (**⬇️ New version ready**), and Update then switches over in seconds. The background download has its own limit, **Background download limit** in Admin → Config (default 6 hours), because nothing is waiting on it. An image that isn't on every node the service runs on is shown but can't be picked, so this never quietly turns into a download. Both notifications can be turned off in Admin → Notifications → *Background image downloads*. Swarm services only.
- **Sign in to a private image registry, so its services stop showing a false error (Admin → Registries).** OmniGrid asks each image's registry for the current digest to tell *update available* from *up-to-date*. Only Docker Hub could authenticate, so a **private** registry answered 401, no digest came back, and every image from it sat with a red **error** dot — on services that were running perfectly, with the reason buried in the logs. Add the registry's hostname, a username and a token, and those rows resolve normally. Each row has a **Test** button: name a repository (`user/image:latest`) and it runs the real update check, so a pass there is a pass on the next refresh; leave it blank and it only confirms the login is accepted, and says so. Passwords are write-only — saved credentials show as "Stored", blank keeps what's there, and a tick clears it. Saving re-checks your images straight away rather than waiting for the cache to lapse. Two registry quirks are handled: one that asks for a catch-all scope and then refuses to grant it (Forgejo does this — OmniGrid retries the way Docker itself asks), and one that wants plain HTTP auth with no tokens at all. Docker Hub credentials are unchanged, still `DOCKERHUB_USER` / `DOCKERHUB_TOKEN` in `.env`. A credential is only ever sent to the exact hostname it was stored for. Each row also decides whether to **verify the registry's TLS certificate** — on by default, and worth knowing that it previously wasn't a choice at all: update checks borrowed the Portainer connection's TLS setting, so running Portainer with a self-signed certificate quietly switched off certificate checking for every registry too. That decision is now per registry, and untick it only for a registry on an internal CA — the page says as much underneath the box when you do.
- **When a service won't start, the drawer can now tell you why — and put it back the way it was.** Swarm's answer to a service that died on startup is `task: non-zero exit (255)`, which is the exit status of a process whose actual complaint — a missing setting, a volume it couldn't write, an image built for the wrong architecture — went to its own log and vanished with the container. The drawer now has a **Why did it fail?** button that goes and reads that log, names the cause in plain language, and shows the log lines it based that on, so you can judge the verdict rather than take it on faith. It recognises the common startup failures: wrong architecture, a start command that isn't in the image, config it refused to parse, a required setting that wasn't supplied, permissions on a mount, a port already taken, credentials its database rejected, a migration that didn't finish, a dependency it couldn't reach, and being killed for memory. When it doesn't recognise the failure it says so and still shows you the log, because a confident wrong answer is worse than none. Alongside the verdict it offers only the fixes that cause actually warrants — never a restart into a permissions problem — including **Roll back to previous version**, which asks Swarm to restore the image, environment and mounts the service ran before its last update. That is the answer when something updated and stopped starting, and it is offered only when Swarm still has that previous version to give.
- **Ask the AI to bounce the port a device is on, without looking the port up yourself.** "Get the interface on switch52 holding mac 6c:63:f8:53:bd:1f and bounce it" now works end to end: the AI asks the switch which port has seen that address, then bounces the port it found. The address can be written any way you have it — colons, dashes, dots or bare hex. If the address turns up on more than one port it will say so and ask which, rather than guess, since one of them is usually a trunk to another switch and bouncing that would take out everything behind it. The lookup is read-only but still asks you to confirm before it touches the switch, and the confirmation now names the host and address so you can see what you are approving.
- **One-click fix for a Docker node that can't reach its socket.** When Troubleshoot finds that the socket is there but the SSH user has no access to it, it now offers to fix that for you instead of telling you which command to run. On TrueNAS the change goes through the appliance's own API so it survives an upgrade, and the result is confirmed by actually re-opening the socket rather than trusting the command's exit code. It asks first, and says why it asks: access to the Docker socket is equivalent to root on that machine.
- **Optionally save a device’s configuration before rebooting it (Admin → SSH).** Answering "yes" to a switch’s *"you haven’t saved your changes"* question does not save them — it means "carry on anyway", so they are lost. If you want unsaved changes to survive a reboot, set a save command (Cisco gear uses `write memory`) and OmniGrid runs it first. Left blank — the default — nothing changes: the device reboots onto its last saved configuration. Note that the port-bounce safety net relies on changes *not* being saved, so think twice before enabling this on a switch you bounce ports on.
- **Bounce a single switch port (`/bounce`, AI, Cmd-K).** When one device on a switch misbehaves, the fix is usually a link-flap on *its* port — not a reboot of the whole switch, which drops every other port with it. `/bounce <switch> <interface> [seconds]` shuts the port, holds it down (30s by default, tunable and overridable per run), and brings it back, then notifies you. You can also just ask — "bounce port 37 on switch52" — from Telegram or the AI sidebar, or type `/bounce switch52 gi37` into Cmd-K. Every run is confirmed first, lands in History with who ran it, and refuses an interface name that isn't a plain interface name.
- **Optional dead-man switch for port bounces (per host, Admin → Hosts → SSH).** Bouncing the port your own SSH session runs through would normally leave it down until someone walks to the rack. With the failsafe enabled, OmniGrid tells the switch to reboot in N minutes *before* it touches the port and cancels that reboot only once the port is back — so a self-inflicted lockout resolves itself by reverting to the saved config. It refuses to bounce at all if the switch doesn't confirm the reboot was scheduled, and tells you plainly if the cancel didn't land.
- **Optional: native tool-calling per AI provider (Admin → AI → each provider card).** When the assistant needs to look something up — recent logs, failure history, a host's full record, an SSH diagnostic — it currently has to *write the request out in text* and OmniGrid parses it back. That's why it sometimes forgot the call or malformed it. Ticking **Use native tool-calling** instead sends those tools as structured definitions the provider itself validates, so a malformed or incomplete call stops being possible. It's **off by default and per-provider**, because each provider's format differs and wants confirming once: turn it on for one provider, ask a diagnostic question ("why is &lt;host&gt; paused"), and check it still answers. If anything looks off, untick it — the existing text path stays in place as a fallback.
- **The assistant can now actually answer questions about a specific host.** Asking "tell me about &lt;host&gt;", "why is &lt;host&gt; paused", or "how much disk is left on &lt;host&gt;" used to get a vague answer — or "I have no data on that host" — because the assistant was only ever shown a summary of the first 30 hosts, in curated order. On a fleet larger than that, the rest were **invisible to it**. Now it always receives a complete roster of every host, problem hosts are prioritised in the detailed sample, and it can pull a host's **full record on demand** — live CPU / memory / per-mount disk, OS and hardware, uptime, network interfaces, temperatures, UPS / battery, pending package updates, detected ports, and per-provider state including *why* a provider paused and its last error, plus that host's recent failure history. It's read-only, works in both the web assistant and Telegram, and it now looks the host up instead of guessing or telling you to go check the web UI.
- **Resume auto-paused sampling straight from the assistant (`/resume`).** When a host's provider gets auto-paused after repeated failures, OmniGrid sends you a "Host sampling paused: &lt;host&gt; (&lt;provider&gt;)" alert. You can now just **reply to that alert** — "resume sampling for this" — and the Telegram or web assistant actually resumes it, instead of telling you to go click the chip in the host drawer. It reads both the host and the provider out of the alert. Also available as `/resume <host> [provider]` in Telegram and in the Cmd-K palette / AI-sidebar slash picker. Naming a provider resumes just that one; leaving it out clears the whole-host pause **and** every paused provider on that host. This one is **not** destructive — it only re-enables probing — so it runs without a confirmation step. To clear **every** paused host at once, ask "resume all paused hosts" in the Telegram or web assistant, or send `/resume all` — the reply lists which hosts were resumed, or says nothing was paused.
- **Update a host's OS packages from the AI, Cmd-K, or Telegram (`/osupdate`).** A new command runs a full OS package update on a host over SSH — `apt-get update / upgrade / dist-upgrade / autoremove` (or `yum update / upgrade`), plus Pi-hole and snap refresh when present, with an optional Raspberry Pi **firmware** step and an optional **reboot** after. Say "update dns01", "update dns01 with reboot", or "osupdate web01 firmware" to the AI; type `/osupdate <host> [reboot] [firmware]` in the Cmd-K palette or the AI-sidebar slash picker; or send `/osupdate <host> [reboot] [firmware]` to the Telegram bot (alias `/patch`). It's **admin-only and destructive** — it confirms first (inline chip in the sidebar, dialog in Cmd-K, typed-confirm on Telegram unless "Allow destructive commands" is on). Because an update can take minutes it runs as a **background job**: you get an immediate "update started" acknowledgement and a **notification when it finishes**, and every run is recorded in History. This is distinct from the existing `/update` (which pulls new Docker images) — `/osupdate` updates the host's operating-system packages. The SSH command's wall-clock cap is the new `SSH_UPDATE_TIMEOUT_SECONDS` tunable (default 30 min).
- **A second OIDC / SSO provider alongside Authentik.** OmniGrid now supports more than one OpenID Connect identity provider at once — **UnifiedSSO** ships as a built-in second provider next to Authentik. The **Admin → OIDC / SSO** tab gains a provider selector (shown when more than one is configured), and the login page shows **one "Sign in with …" button per configured provider**. Each provider is configured and tested independently, and admin rights are mapped per provider: Authentik keeps its **group-membership** model, while UnifiedSSO uses a **role claim** (a user with `role = ADMIN` becomes an admin, everyone else read-only). Existing Authentik setups are untouched — same routes, same redirect URI, same settings. **Auto-register (dynamic client registration):** for providers that support it, paste a provider-issued initial-access-token and OmniGrid registers itself and fills in the Client ID / secret automatically instead of copy-pasting them by hand.
- **Reboot a host from the AI (web sidebar, Cmd-K, and Telegram).** Asking the assistant to "reboot switch52" / "restart the opnsense box" now actually reboots the machine over SSH instead of replying that it can't — using the same device-aware reboot the Telegram `/restart` command uses (`reload` on a Cisco switch, `sudo reboot` on Linux). It's **admin-only and always confirms first** (an inline Yes/Cancel chip in the AI sidebar, a dialog in Cmd-K, and — on Telegram — only when "Allow destructive commands" is enabled, otherwise it points you at `/restart`). The target host must have **SSH enabled** (a read-only-monitored host returns a clear "enable SSH first" message). Every reboot is recorded in **History**.
- **OPNsense** — the app now shows **CPU temperatures**. The drawer lists the **current temperature per core** (coloured green/amber/red), and once a couple of days of samples accrue it adds a **max-temperature trend** sparkline ("Peak X°C · avg Y°C"). All from the data the app already pulls — no extra agent, and nothing crosses into host telemetry.
- **Reboot non-Linux devices over Telegram `/restart`.** The reboot command is no longer hardcoded to `sudo reboot` — network gear that isn't a Unix shell (an old Cisco switch reboots via `reload`, with a `Y/N` confirmation prompt) can now be rebooted too. Set a per-host **Reboot command** (and an optional **Reboot prompt answer**, e.g. `Y`, that's typed into the device's confirmation prompt) under **Admin → Hosts → SSH**, or a fleet-wide **Default reboot command** under **Admin → SSH**. Blank everywhere keeps the `sudo reboot` default for normal Linux hosts. **Follow-up patch:** a per-host reboot command now runs over an interactive shell session rather than an SSH "exec" request, because network switches commonly refuse exec (which made the reboot hang until it timed out). The device's output is also captured and shown in the failure reply — so if it stalls at a prompt, you can see exactly what it's asking and adjust the **Reboot prompt answer**. A reboot that the device acknowledges (e.g. a switch printing "Shutting down …") is now reported as success immediately, instead of waiting for the session to drop and timing out.
- **Manage a Portainer-less Docker node directly (over SSH).** A node running plain Docker with no Portainer can now be added under **Admin → Docker Nodes** — OmniGrid opens an SSH connection to its Docker socket (`/var/run/docker.sock`), reusing your existing **Admin → SSH** credentials (no daemon TLS, no certs, optional per-node user / port / password override). Its containers appear in the **Stacks** and **Nodes** views alongside the Portainer fleet, grouped by `docker compose` project, with a **"Direct"** pill and a user-chosen brand icon (e.g. TrueNAS) on the Node card, plus live CPU / memory / disk. Per-container **restart**, **remove**, and **update** (recreate with a fresh image pull — volumes / networks / env preserved) all work over SSH, with the action audit-logged the same as Portainer ops. Works additively next to Portainer, or as the sole backend if you don't run Portainer at all. Known limits (documented in `docs/guidelines/docker_nodes.md`): no stack/compose-level update on a raw daemon (update each container individually), and no Swarm-only actions (n/a for standalone Docker). A new `DOCKER_DIRECT_TIMEOUT_SECONDS` knob bounds the per-call SSH budget. TrueNAS SCALE is the reference target (enable SSH; its app containers are middleware-managed, so restart is safe but recreate may be reconciled). **Follow-up patch:** TrueNAS SCALE app stacks and containers — which the catalog namespaces with an `ix-` prefix (`ix-dockge`, `ix-dozzle`, `ix-syncthing`, `ix-beszel-agent`, …) — now show their brand icons in the Stacks view; the resolver strips the `ix-` namespace before matching, with both light and dark themes covered.
- **Update a `docker compose` stack on a direct-Docker node over SSH.** A Portainer-less node stores no compose file, so OmniGrid couldn't update its stacks — now you can record a compose project's **compose-file path** in **Admin → Docker Nodes**, and that stack gets a normal **"Update stack"** button that runs `docker compose pull && up -d` on the node over SSH (with the output captured in the op log).
- **Reach a direct-Docker node over TCP+TLS** (as an alternative to SSH). Pick **TLS** as the node's transport in **Admin → Docker Nodes** and paste the daemon's CA + a client certificate / key; OmniGrid talks to `tcp://host:2376` directly. SSH stays the default and the recommended option (it also enables the compose-stack update above, which TLS can't do).
- **Manage Swarm services on a Portainer-less Swarm manager.** If a direct-Docker node is a Swarm **manager**, OmniGrid now surfaces its **services** (replica counts, health, image-update status, placements, and the per-task failure history in the service drawer) alongside containers, and **Restart** works on them. The **Nodes** view shows the whole Swarm — a card per Swarm node (role / state / capacity), not just the manager — so a Swarm reached only over SSH/TLS is manageable without Portainer.
- **Direct-Docker stats fallback for Portainer worker nodes (opt-in).** When Portainer can't fetch a worker node's container stats — the "Portainer agent unreachable" case that shows the amber *Swarm agent unhealthy* banner and leaves CPU / memory bars empty — OmniGrid can now **SSH to that node's Docker daemon and read the stats directly**, so the bars stay populated. It's **off by default** and gated twice: a master toggle under **Admin → Docker Nodes**, plus the node's curated host must have **SSH enabled** in Admin → Hosts (matched to the Swarm node by hostname / address / label). It only fills stats Portainer couldn't — a working Portainer stats call is never replaced, and the unhealthy-agent banner still fires so you know the agent itself needs attention.
- **Portainer-unreachable graceful degradation.** When OmniGrid can't reach the Portainer API, the **Stacks / Services / Nodes** views now keep showing your **last known fleet** (instead of blanking out) with a clear **"Portainer unreachable since X — showing the last known data"** banner and a **Retry now** button; the data age keeps counting up so you know how stale it is. While Portainer is down, its actions (restart / remove / update / stack) **fail fast with a clear reason** rather than hanging, and any directly-managed Docker nodes keep working normally. A background probe checks Portainer every 30s (tunable via `PORTAINER_HEALTH_PROBE_INTERVAL_SECONDS`) and the banner clears automatically the moment it recovers.
- **FlareSolverr** — the card now shows the **oldest open session's age** ("Oldest session 7h", amber once it's been open more than 6 hours) so you can spot a **leaked / stale browser session** that a scraper never cleaned up — FlareSolverr itself doesn't timestamp sessions, so OmniGrid tracks when each first appeared. Reported by the **status** action too.
- **RustDesk** — the device list now shows **when each offline device was last seen** ("last seen 3d ago"), so you can tell a briefly-offline machine from a long-dead one at a glance.
- **Nginx Proxy Manager** — the card now flags **Let's Encrypt certs that failed to auto-renew** (expired certs that should have renewed themselves — re-run the renewal), and the drawer lists **which hosts are 404 / dead** by name. Both are reported by the **status** action too.
- **netboot.xyz** — the card now shows the **assets-directory disk usage** (the total size of the downloaded boot images), reported by the **status** action too. Shown when the webapp reports per-asset sizes.
- **Grafana** — the card's alerting line now reads **"N of M firing"** (firing rules out of the total), and a new **Test a datasource** action (AI / Telegram) health-checks a single datasource by name and reports whether it's healthy. The firing count is shown against the total by the **status** action too.
- **GitSync** — each sync pair now shows its **time since last successful sync** (e.g. "synced 3h ago", or "never synced") with a stale badge when it's overdue, the card flags how many pairs are **failing** (their last sync errored — distinct from merely overdue), and a new **Retry failing pairs** action (drawer button + AI / Telegram) re-syncs only the failing pairs in one click. The failing count is reported by the **status** action too.
- **Forgejo** — the card now shows your **activity this week** (contributions — commits, PRs, issues, reviews — from your Forgejo heatmap) with a 14-day activity sparkline in the drawer, and a new **Sync all mirrors** action (drawer button + AI / Telegram) triggers a mirror sync on every mirror repo at once, instead of one at a time. The activity stat is reported by the **status** action too.
- **Jellyfin & Emby** — the card now shows **why** the active streams are transcoding (a "codec · bandwidth · subtitle …" breakdown beside the transcode count, read straight from each session's transcode reasons), the now-playing rows label each session's transcode cause, and a new **Stop all transcoding streams** action (drawer button + AI / Telegram, confirm-gated) frees the server's CPU in one click. Both apps get all of this from the shared media-server base.
- **Tdarr** — the card now shows an **"ETA empty"** estimate (how long until the transcode queue clears, at the recent completion pace) when there's a queue, and the drawer adds a **health-check pass rate** (the share of files that passed their health check, flagged amber when it dips). Both are reported by the **status** action too. (No new settings — the ETA reuses the existing Tdarr sampler.)
- **Tracearr** — the drawer gains a **top-offenders** list (the users with the most recent account-sharing violations) and a **top violation types** breakdown — rolled up from the recent violations since Tracearr has no aggregation endpoint — plus a **per-server bandwidth** breakdown (each media server's live stream bandwidth, derived from the active streams). The **status** action reports the top offender + top violation type too. The card itself is now leaner: the plays sparkline, streaming-quality bar, and platform chips moved into the drawer.
- **Tautulli** — the card gains a **"This week"** watch-time stat (total hours streamed in the last 7 days) and a **"Peak today"** concurrent-stream count, and the drawer adds the **most-active library**, the **most-played title** (last 30 days), the **peak concurrency** over 30 days, and a **concurrent-streams trend** sparkline backed by a new local sampler — so Tautulli now has an OmniGrid-owned streams-over-time trend like Plex and Emby instead of round-tripping its history on every render. All reported by the **status** action too. Two new Admin → Config knobs tune the sampler cadence + retention.
- **Kavita** — the card now shows a **reading-activity rate** ("~45 min/day read") with a drawer trend sparkline, derived by sampling the cumulative server-wide reading time and diffing it day-over-day (a reset/reinstall is skipped, never faked). Reported by the **status** action too. Reuses the existing Kavita sampler — no new settings.
- **Speedtest Tracker** — a new **below-floor reliability** stat: set your ISP-advertised download speed as a per-instance floor and the card flags the **% of recent tests below it** ("2 of 12 tests below 500 Mbps"). The floor is editable in both the Admin → Apps instance editor **and** the card's gear-flip settings (same setting, either updates the other), with a **Recommend** button that suggests a sensible floor (~90% of your median download) from the chip's own history over a chosen number of days. Defaults to off until set.
- **Rundeck** — the card now surfaces a **recent execution failure rate** ("2 of 12 recent runs failed", danger-tinted) — the CI-health signal a scheduler dashboard wants — reported by the **status** action too, with a drawer **failure-rate trend** sparkline backed by a new local sampler ("is my automation getting flakier?" over 30 days). It also shows the **average run time**, the **scheduled-jobs** count, the **executions-per-day** throughput (runs in the last 24h), and the **next scheduled run** ("Next: Nightly Backup in 2h", on Rundeck 4.x/5.x). Two new actions land as confirm-gated per-row buttons: **⏹ Abort** on each running execution ("kill the stuck job") and **🔁 Retry** on each failed recent execution (re-run it), both also available via AI/Telegram. Two new Admin → Config knobs tune the sampler cadence + retention. The drawer now also shows a **per-project failure-rate breakdown** (which project is flakiest — one row per project with finished runs, flakiest first), and the **status** action calls out the flakiest project by name.
- **FlareSolverr** — a new **Clear all sessions** action destroys every open browser session in one click (confirm-gated) — the cleanup operators reach for when sessions leak and start slowing the host. It loops over the live session list and reports how many were cleared (and any that wouldn't die).
- **App cards — generic diagnostics panel.** Every app card's drawer can now show an **Endpoint diagnostics** panel that explains *why* a value is empty or 0: the upstream's actual per-request HTTP status, parsed-row count, and response snippet, plus a self-diagnosed hint (e.g. a 403 → exactly which API privilege / credential to fix). Apps opt in by stamping the data; OPNsense is the first to use it (its services / firewall-states / DHCP diagnostics now flow through the shared panel), with more apps to follow.
- **OPNsense** — the card now **self-diagnoses** when a stat reads 0: the drawer shows a per-endpoint diagnostics panel (the firewall's actual HTTP status + row count + response snippet for the services / firewall-states / DHCP fetches) and, when a count is 0 because of a missing API-user privilege, a banner that names exactly which privilege to grant (e.g. *"Services: HTTP 403 — grant the API user the 'Status: Services' privilege"*). No more silent zeros.
- **netboot.xyz** — the card now surfaces an **untracked-assets** count (orphaned / old downloads not referenced by the current boot menu) as a warning-tinted stat, the drawer lists exactly which files are untracked, and a new **Clear untracked boot assets** action deletes them in one click (confirm-gated; only the untracked files are removed — tracked boot assets are never touched, and the computation refuses to run on an unrecognised catalog shape so it can't mis-flag a tracked file).
- **RustDesk** — the card now surfaces **stale devices** (registered peers that haven't checked in for a configurable window, default 30 days — "N machines to clean up", with a new **Stale RustDesk devices** action that lists the oldest first) and an **OS breakdown** of the fleet (Windows / macOS / Linux / …). The drawer also gains an **online-peers trend** ("peak N · avg M concurrent devices" over 30 days) backed by a new local sampler, since RustDesk Server Pro exposes only current peer state. Three new Admin → Config knobs tune the sampler cadence, retention, and the stale-device window.
- **Tdarr** — the card now flags an **idle node** (a worker node that joined and has capacity but is processing nothing — "1 node joined but not processing") and the drawer shows **per-node throughput** (live fps + active workers for every registered node, so an underused node stands out). The bloated-files list also gains a per-row **♻ Requeue** button (re-transcode one file straight from the list, confirm-gated) alongside the existing bulk requeue.
- **Tracearr** — the card gains a **violation-rate** stat (account-sharing violations per 100 plays — the abuse-intensity signal, reported by the **status** action too) and two drawer trend charts backed by a new local sampler: a **violation trend** ("is abuse trending up?" with an "▲ up / ▼ down N this week" caption — answerable now that the rolling 7-day count is sampled over time) and a **fleet concurrency trend** ("peak N · now M" active streams over 30 days, independent of Tracearr's own retention). Two new Admin → Config knobs tune the sampler cadence + retention.
- **Seerr (Overseerr / Jellyseerr)** — the request list in the app drawer becomes actionable: every **pending** request gets per-row **✓ Approve** and **✗ Decline** buttons (decline confirms first), so you can clear the approval queue without leaving OmniGrid. The buttons resolve the exact request, while the existing "approve / decline X" AI / Telegram actions still match by title.
- **UniFi** — the **device** and **client** lists in the app drawer become actionable: each device gets a per-row **Restart** button and each client a per-row **Block** button (both confirm first), targeting the exact device / client by MAC — the one-click drawer equivalent of the existing restart / block AI / Telegram actions.
- **Kavita** — the **libraries** list in the app drawer gains a per-row **Scan** button to re-index a single library, plus a matching "scan the <name> library" AI / Telegram action — alongside the existing scan-everything action.
- **Tdarr** — the live **worker** list in the app drawer gains a per-row **Cancel** button to abort one running transcode (confirms first), plus a matching "cancel the <file> transcode" AI / Telegram action — finer-grained than the existing cancel-all-jobs action.
- **OPNsense** — the **services** list in the app drawer becomes actionable: each service gets a per-row **Restart** button (confirms first) — the one-click drawer equivalent of the existing "restart the <name> service" AI / Telegram action.
- **Nginx Proxy Manager** — the card becomes a cert-safety dashboard: a **"Next cert"** stat showing how many days until the soonest certificate expires (coloured by urgency), a **"Plain HTTP"** warning when any enabled proxy host is served without an SSL cert, and a drawer **soonest-expiry certificate list** with status dots. Each Let's Encrypt cert gets a one-click **Renew** button (also a "renew the cert for app.example.com" AI / Telegram action), plus a **Renew all expiring certs** action that refreshes every renewable cert about to lapse at once. The status action now calls out the soonest expiry, any already-expired certs, and plain-HTTP hosts. (Custom-uploaded certs can't be auto-renewed — they're flagged, not renewed.)
- **Tautulli** — the card gains an **engagement stat** ("Avg watched 78%" — the mean completion across recent plays, plus the share actually finished, reported by the **status** action), a drawer-only **direct-vs-transcode trend** chart (two lines on one scale over 30 days with an "N% transcoded" caption — the signal that justifies a faster CPU / GPU), and a **Stop all transcoding streams** action (one-click "free the CPU" that ends every transcoding session at once, behind a confirm — also an AI / Telegram action).
- **Plex** — the card gains a **concurrent-stream trend** (a new local sampler drives a streams-over-time sparkline in the drawer + a "peak N · now M" stat, since a bare Plex server keeps no concurrent-stream history of its own), a **"+N this week"** chip counting library items added in the last 7 days (also reported by the **status** action), and a **Scan one Plex library** AI / Telegram action that re-indexes a single named section ("scan the Movies library") alongside the existing scan-all. Two new Admin → Config knobs tune the sampler cadence + retention. (Items-this-week is best-effort — hidden when the probe fails rather than shown as a misleading 0.)
- **Bazarr** — the card gains a **subtitle-backlog trend** (a new local sampler drives a backlog-over-time sparkline in the drawer + a "backlog down N this week" stat, since Bazarr keeps no wanted-count history), the **names of throttled providers** ("Throttled: OpenSubtitles, …" beyond the bare count), and a **"N subtitles today"** chip — all reported by the **status** action too. Two new Admin → Config knobs tune the sampler cadence + retention. (Throttled-provider names + today's count are best-effort across Bazarr versions.)
- **UniFi** — new **Block / Unblock a client** AI / Telegram actions (by name or MAC — "block the kid's iPad at bedtime"); blocking is gated behind a typed confirm.
- **UniFi** — the firmware-update footnote now **names the devices** that need an update (e.g. "2 update(s): USW-Garage, U6-Attic") instead of just a count, on the card + the status action.
- **UniFi** — the card now shows **per-AP client load** (the busiest access point — "AP-LivingRoom — 23 clients" — to spot an overloaded radio, plus a per-AP distribution in the drawer) and a **client-occupancy trend** ("clients over time" sparkline + "peak N clients"), backed by a new local sampler since UniFi's Integration API keeps no client-count history of its own. The busiest AP is reported by the **status** action (AI / Telegram) too. Two new Admin → Config knobs tune the sampler cadence + retention. The card now also shows **live WAN throughput** (↓/↑ Mbps) with a drawer **WAN detail** block (plan speed, uplink utilisation %, latency, public IP), and each per-AP distribution bar gains its **radio channel + channel-utilisation** ("ch 36 (5G) · 42% util", flagged red when congested) — both reported by the **status** action too.
- **Grafana** — the card turns into an observability mirror: it now reports **unhealthy datasources** (probes each datasource's health endpoint — "1 of 4 datasources unhealthy" with the names, the single most useful Grafana-admin signal) and the count of **firing alerts** (a 🚨 chip with the rule names, plus an amber "N pending"), from Grafana's unified-alerting API. Both are shown only when something's actually wrong, and are reported by the **status** action (AI / Telegram) too. (Datasource health + firing alerts need an Admin / alerting-capable token; they're hidden otherwise.)
- **qBittorrent** — the downloading list grows two per-row actions: **Recheck** (re-verify a torrent's files) and **Force-resume** (start it now, bypassing the queue) — also available as AI / Telegram actions.
- **qBittorrent** — a one-click **Toggle alternate speed limits** action ("slow it down / full speed") on the card + AI / Telegram, reporting which way it flipped.
- **qBittorrent** — the card now flags **stalled downloads** (a 🛑 "N stalled" chip — torrents stuck with no peers, the actionable seedbox alert) and shows the **longest active download** with its ETA and % done, so you can see at a glance when your queue will clear. Both are also reported by the **status** action (AI / Telegram). No extra calls — derived from the torrent list the card already fetches.
- **Prowlarr** — the drawer adds an **average response-time trend** (a query-weighted fleet average sampled per tick into a "are my indexers getting slower" sparkline with a "now Xms · peak Yms" footnote) on top of the failure-rate views.
- **Prowlarr** — two upgrades to spot and fix failing indexers faster: the drawer now shows a **per-indexer failure-rate distribution** (horizontal bars of the worst-failing indexers, colour-coded green/amber/red, from stats Prowlarr already returns — no extra calls), a richer view than the single "most failing" line; and a new one-click **"Test all indexers"** health sweep (also an AI / Telegram action) that tests every enabled indexer's connectivity and reports which are unreachable (with the reason and a FlareSolverr hint). The sweep tests each indexer individually under a time budget so it returns a clean result instead of timing out on a large indexer set.
- **Kavita** — the card is now a **reading dashboard**, not just an inventory count: it surfaces **active readers**, **total reading time**, and the **most-read series** (all from data Kavita already returns — no extra calls), the **status** action reports them too, and a new **"Most read"** action shows your most-read series as a **poster wall**. (Reading-activity needs an admin Kavita API key; it's hidden otherwise.)
- **Radarr / Sonarr / Lidarr / Readarr** — four upgrades across the whole \*arr family: a **"disk full in ~N days"** chip on every card (the forward-looking projection of your library's growth, now visible without opening the drawer); a **"Today"** chip counting what releases / airs today (movies, episodes, albums, books); a **download-queue-depth** sparkline in the drawer alongside the library-growth and free-disk graphs; and a per-download-queue-row **"Blocklist & search"** button (and AI / Telegram action) that, for a stuck grab, removes and blocklists the bad release then kicks off a fresh search — the one-click fix operators reach for on a stalled download.
- **Version-check cadence is now tunable** — Admin → Config gains a **"Version-check poll cadence"** knob (default 60s) controlling how quickly the "New version — reload" banner appears after a deploy. Lower it (e.g. 15s) to notice fresh deploys faster, or raise it to cut idle traffic.
- **AdGuard Home** — the card now surfaces the **slowest upstream DNS resolver** (the "why is DNS slow" stat) and your **custom-rule count**, and the drawer adds a **top-blocked-domain distribution** — horizontal bars of the 10 most-blocked domains, merged across every AdGuard instance. All from data AdGuard already returns (no extra calls). The **status** action reports the slowest upstream + custom rules too. New **per-client AI / Telegram actions**: "stop blocking ads for the &lt;client&gt;" disables filtering for one AdGuard client (by name or IP) fleet-wide, and "resume blocking ads for the &lt;client&gt;" turns it back on.
- **Stats dashboard** — a new **Samplers** card (before Total samples) shows how many sample-bearing tables are actively persisting rows out of the full roster, and the **per-table breakdown** now covers every sampler — including the per-app samplers (AdGuard / Pi-hole / ddns-updater / Fing / FlareSolverr / Speedtest / Prowlarr / qBittorrent / Tdarr / Kavita / Seerr / *arr) and per-host baselines / prayer-times — that were previously missing. New `*_samples` tables are now auto-discovered so the list can't silently drift again.
- **Apps nav** — a red down-count badge now sits on the Apps top-nav item (the app-level twin of the Hosts down badge), showing how many pinned apps are **down or degraded** at a glance — primed on every page load so it's accurate even before you open the Apps view.
- **APC UPS** — the card now draws a **battery / output-load / runtime-remaining trend**: a runtime-remaining sparkline (with its lowest point called out) plus battery-% and output-load mini-sparklines, over a tunable window (Admin → Config, default 7 days). No new infrastructure — it reads the SNMP samples OmniGrid already persists for the host, so a UPS card finally shows where the runtime headroom is trending instead of just the instantaneous number. **Follow-up:** the card now also shows **power-quality** readings from the PowerNet-MIB — **input** and **output voltage**, **mains frequency**, the **cause of the last transfer to battery** (brownout / blackout / sag / spike / …), the **last self-test result**, and a **"battery needs replacing"** warning when the UPS flags it. All read-only SNMP (no commands are ever sent to the UPS), persisted alongside the existing battery / load samples so the card renders straight from the database. The same power-quality rows now also appear in the **Hosts → host drawer UPS card** (the live host row), so a UPS host shows input/output voltage, line frequency, last transfer and self-test there too.
- **Nginx Proxy Manager** — the card now shows **access-list usage** (how many access lists exist and how many enabled proxy hosts are protected by one) with a new **"List access lists"** action that names each list and how many auth users / IP rules / proxy hosts it covers. The drawer also draws a **config-drift trend** — a proxy-host-growth sparkline with an "added N this week" caption, plus a plain-HTTP-host drift line when any site is served without SSL (NPM exposes no traffic metric, so OmniGrid samples the config counts over time). Sampler cadence and retention are tunable in Admin → Config.
- **netboot.xyz** — the card / AI can now list the **downloaded boot assets** ("what can I PXE-boot right now": the kernels / initrds / ISOs cached locally, with sizes) via a new **"Downloaded boot assets"** action and a drawer list — surfaced from data the dashboard probe already pulls. A new **"Update the boot menu"** action triggers a boot-menu update to the latest upstream release over netboot.xyz's socket.io control channel (confirm-gated, since it changes what every PXE client boots) — and reports honestly when it can't confirm the trigger rather than claiming a false success.
- **Grafana** — building on the datasource-health + firing-alert counts already on the card: a new **"Firing alerts"** AI / Telegram action lists the currently firing (and pending) alert rules as rows, each firing row with a ⏸ **Pause** button; and **"Pause / resume an alert rule"** actions toggle a rule by name via the provisioning API (pausing is confirm-gated — it stops the rule evaluating). The drawer also draws a **firing-alert trend** — a "monitor of the monitor" sparkline (OmniGrid samples the firing-alert count over time so you can see "alerts have been firing more this week"), shown only once the window has actually seen an alert fire. Sampler cadence and retention are tunable in Admin → Config.
- **Apprise** — the card now shows a **per-service breakdown** ("2 Discord · 1 Email · 1 Telegram") and, when the apprise-api config tags its URLs, **per-tag routing counts** ("#admins ×3" — which tag reaches how many endpoints). Two action upgrades: a new **"Test all endpoints"** one-click skill fans a test out to every configured endpoint ("is my whole alert chain alive?"), and the **"Send a notification"** action now supports **styled types** — lead the message with `success:` / `warning:` / `failure:` (or a ✅ / ⚠️ / ❌ emoji) and the AI / Telegram bot fires a coloured alert instead of a plain info one. (Writing notification URLs from OmniGrid stays deliberately out of scope — a notification gateway is kept read-only.)
- **GitSync Connector** — the card now flags **stale sync pairs** (enabled pairs whose last sync is overdue past a tunable threshold, or that have never synced), names the **stalest pair** and the **longest-running** one, and — in the drawer — draws a **mappings-synced growth line** ("+N this week") plus an **alert-error trend** when the window saw any errors (OmniGrid samples the mirror totals into a new history table; GitSync charts none itself). The **status** action reports the stale-pair count + stalest / longest-run too. Sampler cadence, retention, and the stale-pair threshold are tunable in Admin → Config.
- **Forgejo** — the card now answers "what needs me?" instead of just raw counts: it surfaces **PRs awaiting your review** and the number of PRs / issues **assigned to you** (far more actionable than the total open count), and — in the drawer — draws an **open-backlog burn-down sparkline** with a **"backlog up/down N this week"** caption (OmniGrid samples the open-PR/issue backlog into a new history table; Forgejo charts none itself). Two new AI / Telegram actions: **failing CI / Actions runs** aggregates the failed Actions runs across your most-recently-updated repos ("is my CI red?"), and **sync a mirror** triggers a push/pull mirror sync for one repo by name. Sampler cadence and retention are tunable in Admin → Config.
- **Fing** — new app integration. Pin your Fing Agent / Fing Desktop (Local API key) and the card shows **online / total devices**, **offline count**, **new-device count** (an unknown device that recently joined the network), a **device-type breakdown**, an **online-device occupancy trend** sparkline (sampled locally, since Fing's Local API keeps no history), and a **device list** (online first, with type / vendor / IP + a 🆕 badge for newcomers). AI / Telegram actions: **network status**, **list devices**, and **is &lt;device&gt; online** by name / IP / MAC. **Follow-up patch:** the same integration works with the **Fing Agent Docker container** — its Local API is off by default, so enable it (and set a port + key) from the Fing app / web dashboard, then point the chip at that port (default 49090; the container's published port 44444 is UPnP discovery only, not the API). The catalog template now covers both ports, and a chip discovered as either "Fing" or "Fing Agent" gets the same
  Added a **Scan now** action (card button + AI / Telegram) — the Fing Local API is read-only and the agent scans continuously, so it force-refreshes the agent's latest device state on demand.
  card. The drawer now also surfaces the **new devices by name + MAC** (the "unknown device joined your network" detail, not just a count) and an **offline-but-known** device list (known devices that dropped off); a dedicated **New devices** AI / Telegram action lists the recently-joined devices with their MAC / IP and when they appeared, and the **network status** action now names the newcomers and reports the offline-known count.
- **OPNsense** — new app integration. Pin your OPNsense firewall / router (API key + secret) and the card shows version + **update-available**, **WAN gateway health** (online / total + per-gateway latency & packet loss), **running services**, **CPU + memory + load**, **per-interface throughput** (↓ download / ↑ upload, rate-diffed from the live byte counters), **firewall state-table count**, **DHCP lease count** (Kea or ISC), **uptime** and **temperature**. AI / Telegram actions: **status**, **list gateways**, **list services**, and **restart a service** by name. **Follow-up patch:** corrected the diagnostics API calls that returned 0 — OPNsense's system endpoints use camelCase action names (`systemResources` / `systemTime`, not snake_case, which silently returned the login page), the service search is a GET (not POST), DHCP is now read Kea-first (the modern default) with an ISC fallback, and CPU% + per-interface throughput were added. On boxes where those system endpoints still stay
  unreadable, **memory % and load averages now fall back to parsing the firewall's own `top`-style activity output** (the same source CPU% reads from), so they no longer read 0; the firewall state-table count also tolerates the summary / paginated-list / bare-list shape variants. **Further follow-up:** the running-services list now uses the correct **POST** grid call (it was a GET that silently returned nothing), the DHCP-lease count reads both the modern Kea (numeric active state) and legacy ISC backends over the correct GET endpoints, and the firewall-state / per-interface-throughput counters now coerce OPNsense's string-typed numbers — so services, DHCP, firewall states and the per-interface ↓/↑ throughput list populate instead of reading 0. (If any still read 0, the OPNsense API user needs the matching Diagnostics / Services / Kea page privileges.) **Further follow-up:** the **services** and **DHCP** counts now try every grid shape OPNsense has used across versions (POST bootgrid body, bare GET, and the explicit `current`/`rowCount` query for services; Kea GET + POST and both ISC endpoints for DHCP) and accept the rows under any of the `rows` / bare-list / nested shapes — and when none return rows they log the status + keys of each attempt so a missing page-privilege is diagnosable from Admin → Logs. New **interface throughput** action: ask the AI / Telegram bot for "opnsense interfaces" (or "interface throughput") and it lists each interface with its current **↓ downlink / ↑ uplink** rate, busiest-first.
- Speedtest Tracker — the card and the "latest speed test" action now show a **reliability stat**: how many tests **failed** (and the %) over the history window, so a flaky connection is visible at a glance. As part of this, the long-term median download/upload/ping and the trend sparkline now ignore failed (zero-result) tests, so a few failures no longer drag the "median" down. New **"run a speed test against &lt;server&gt;"** AI / Telegram action picks a named Ookla server (by name / location / sponsor) and runs the test against it.
- ddns-updater — the card now flags **stale records**: a DNS record that reports success but hasn't actually re-pushed within a threshold (default 24 h, tunable in Admin → Config) shows an amber "N stale (no update in >24h)" note, and the **status** action reports it too. Catches a record that silently stopped updating even though it doesn't look like it's failing.
- Tdarr — new pipeline-control actions on the card + AI / Telegram: **Pause** / **Resume** the whole transcode pipeline, **Scan libraries** (find-new), and **Cancel running jobs**. Pause and Cancel are confirm-gated; Resume and Scan are one-click. Complements the existing bloated / failed re-queue actions so the rich Tdarr card is now fully controllable without leaving OmniGrid.
- Plex — the card's active-stream line now shows the **transcode-vs-direct-play split** (e.g. "2 transcoding · 3 direct") alongside the total stream bandwidth, bringing Plex to parity with the Jellyfin / Emby cards. The same split is reported in the **status** AI / Telegram action and the AI context. No extra calls — the data already comes from the active-sessions read.
- Bazarr — the "List missing subtitles" wanted list is now actionable: each movie / episode row gets a 🔍 **Search** button that searches every provider for that item's missing subtitles and grabs the best match. A matching **"Search subtitles for an item"** AI / Telegram action does the same by title ("search subtitles for Dune").
- Prowlarr — the drawer now draws a **per-day query / grab throughput** chart and a **daily failure-rate trend** over time, built from a new history table OmniGrid samples by diffing Prowlarr's lifetime counters (a stats reset is handled cleanly, never a false spike). Complements the existing point-in-time per-indexer failure stats with the over-time view. Sampler cadence and retention are tunable in Admin → Config.
- Tautulli — the card now shows the **top watcher** (last 30 days), and the drawer adds Tautulli's signature analytics: a **top-watchers** list (with avatars) and a **most-played media** list, plus **plays-by-day-of-week** and **plays-by-hour-of-day** distribution charts with a "busiest day / hour" caption. A new **"Most watched"** AI / Telegram action reports the top watchers + most-played titles. No new history table — Tautulli is itself the stats store.
- Kavita — two new AI / Telegram / drawer actions: **Recently added** (the latest series + new chapters) and **On deck** (your continue-reading list with per-title read progress), each rendered as a **rich poster list** (covers fetched server-side so your API key never reaches the browser). The drawer also draws a **library-growth trend** — series count + total size over time — from a new history table OmniGrid samples ("+N series this month"). Sampler cadence and retention are tunable in Admin → Config.
- Jellyfin / Emby — the card now shows the **total streaming bandwidth** and a **transcoding vs direct-play split** whenever something's playing, each Now-Playing row gets a ⏹ **Stop** button, and a new **"Stop a Jellyfin/Emby stream"** AI / Telegram action terminates a session by viewer name or title (confirm-gated) — closing the parity gap with Plex / Tautulli / Tracearr. Both brands get it from the shared base.
- Jellyfin / Emby — more streaming insight, for both brands at once: while something's playing the card now also shows the **distinct viewers and devices** ("2 viewers · 3 devices"); a **"N added this week"** chip surfaces how much new media landed in the last 7 days; the card footnote shows the **total user count** and the **"N on deck"** (Continue-watching / resumable) count; the drawer draws a **daily peak-streams sparkline** plus a **"peak N streams today / peak over the window"** stat (OmniGrid samples the concurrent-stream count into a new history table — neither server keeps that time series itself); a new **"Scan one library"** AI / Telegram action re-indexes a single library by name (e.g. "scan the Movies library") instead of the whole server; and a new **"Send a message to viewers"** action pops a short on-screen message on every active session ("tell everyone dinner's ready"). Sampler cadence and retention are tunable in Admin → Config.
- Tdarr — the card now flags **failed transcodes**, shows the **live transcode speed** (frames/second across active workers) and the **average space reclaimed per transcode**, and — in the drawer — draws a **cumulative space-reclaimed line** ("reclaimed X TB and counting"), a **transcode-queue burn-down**, and a **per-day throughput** chart, all from a new history table OmniGrid samples (Tdarr keeps no time series of its own). The "Tdarr status" action also reports the live speed + failed count. Sampler cadence and retention are tunable in Admin → Config.
- qBittorrent — the card now shows the **global ratio**, **free disk**, **all-time** up/down totals and a warning when the client isn't connected, and — in the drawer — a **download/upload speed sparkline** plus a **free-disk-runway projection** ("disk full in ~N days at this fill rate"), all from a new history table OmniGrid samples (qBittorrent keeps no speed history of its own). The downloading list gains a per-row **pause** button alongside delete, and new AI / Telegram actions **pause / resume one torrent** by name. Sampler cadence and retention are tunable in Admin → Config.
- Prowlarr — the card and the assistant now surface **per-indexer performance**: the overall query failure rate, plus the **most-failing** indexer ("indexer X: 40% of 1,200 queries") and the **slowest** indexer — the single most actionable Prowlarr insight, built from data Prowlarr already tracks. A new **"indexer stats"** action lists every indexer's queries / grabs / failure-% / average response time, worst-first. And three new AI / Telegram actions act on one indexer by name: **enable**, **disable** (gated like a destructive action, since it cuts search coverage), and a live **test** that reports whether it's reachable (and flags a Cloudflare block).
- AI / Telegram — you can now ask about **upcoming releases across all your *arr apps** in one question: "what movies are coming this week", "when does the new season of X air", "any new albums or books releasing soon", "what's on the calendar". The assistant aggregates the release calendar from every configured Radarr / Sonarr / Lidarr / Readarr instance and answers with the full detail the calendar widget shows — title, release date and air time, runtime, and a one-line synopsis — optionally filtered to one media type or one title. There is also a dedicated Telegram **`/upcoming [days] [movies|series|music|books]`** slash command (in the bot's command menu and `/help`) that returns the next-N-days releases grouped by date with per-item type icons, dates and times following your profile's date/time format. **Follow-up patch:** the `/upcoming` window now defaults to **7 days** (override with `/upcoming 14` etc.); episode **air times are converted from the upstream UTC into your
  configured timezone** (and the local date drives the grouping, so a late-night episode lands on the right day) — movies / albums / books are date-only releases and correctly carry no broadcast time; and **runtimes render human-readable** (`102m` → `1h 42m`).
- Sonarr, Lidarr & Readarr — the same treatment Radarr just got, completing the *arr family. Each card now shows the app-specific completion stat (Sonarr: episodes have/total; Lidarr: albums + tracks; Readarr: books have/total), the count **below quality cutoff**, the **total library size on disk**, and — in the status reply — the actual health-warning messages. New **"search for a series / artist / author"** AI / Telegram actions kick a release search for one title, distinct from the library-wide missing search. In the drawer, each card draws **library-growth**, **missing-backlog**, and **free-disk** trend sparklines plus a **disk-free-runway projection**, all from the shared *arr history table OmniGrid already samples.
- Radarr — the app card now also shows the count of movies **below their quality cutoff** (distinct from "missing"), the **total library size on disk**, and — in the status reply — the actual health-warning messages rather than just a count. A new **"search for a movie"** AI / Telegram action kicks off a release search for one title (e.g. "search for Dune now"), distinct from the library-wide missing search. In the drawer, the card now draws **library-growth**, **missing-backlog**, and **free-disk** trend sparklines plus a **disk-free-runway projection** ("disk full in ~N days at this fill rate"), built from a new history table OmniGrid samples for the whole *arr family (Radarr / Sonarr / Lidarr / Readarr) — so the same trends are ready to switch on for the other three apps. Sampler cadence and retention are tunable in Admin → Config.
- Seerr (Overseerr / Jellyseerr) — new AI / Telegram actions turn Seerr from read-only into an approval flow: **Approve a request** / **Decline a request** by title (e.g. "approve Dune"), **Request a TV show** (all seasons), **Retry a failed request**, and **Resolve an issue** by title, alongside the existing request-a-movie. The card now also shows a **failed / stuck request** count and — in the drawer — a **pending-backlog trend** that OmniGrid samples into its own history table, so you can spot "pending has been stuck at 5 for a week". Sampler cadence and retention are tunable in Admin → Config.
- AdGuard Home Sync — the card now shows per-replica detail instead of just a list of failing names: each replica's in-sync state, how long ago it last synced, and (in the drawer) the error when it's failing — so you can see *which* replica is stale and *why*. When the sync API exposes them, the sync interval and total sync count are shown too. The "AdGuard sync status" AI / Telegram action includes the same per-replica staleness detail.
- AdGuard Home Sync — the card now also draws a **sync-reliability trend**: a "in sync N% of the time" headline plus a daily sparkline that dips on any day a replica fell out of sync, with an "M out-of-sync days" caption. OmniGrid samples each AGS chip's replica in-sync count into its own history table (the sync tool keeps no history of its own), so the trend builds up automatically and survives restarts. Sampler cadence and retention are tunable in Admin → Config.
- Pi-hole — the aggregated fleet card now also shows the top queried domain and top client (alongside the existing top blocked), a **queries-vs-blocked activity chart** (from Pi-hole's own 24-hour history), and a **long-term blocked-% trend** that OmniGrid samples into its own history table so it survives Pi-hole's FTL counters resetting on a restart. New fleet actions via AI / Telegram: **Block a domain** / **Unblock a domain** across every Pi-hole host. Sampler cadence and retention are tunable in Admin → Config.
- AdGuard Home — the aggregated fleet card now shows more at a glance: the top queried domain and top client (alongside the existing top blocked), the safe-browsing / parental block split, a **queries-vs-blocked activity chart** (built from the data AdGuard already returns — no extra calls), and a **long-term blocked-% trend** that OmniGrid samples into its own history table so it survives AdGuard's short rolling stats window and a restart. New fleet actions: **Flush DNS cache** (a button on the card) and, via AI / Telegram, **Block a domain** / **Unblock a domain** across every AdGuard host. Sampler cadence and retention are tunable in Admin → Config.
- Speedtest Tracker — the app card now also shows connection-quality stats from each test: jitter and packet loss (when the upstream reports them), plus an ISP / test-server provenance line ("which ISP, which server"). The "latest speed test" AI / Telegram action includes jitter, packet loss, and the ISP/server too. (The trend chart already plotted download, upload, and ping.) The card additionally draws a **long-term trend** — a daily-median download sparkline plus the median download / upload / ping over a configurable window (default a year). OmniGrid samples each result into its own history table, so this trend survives Speedtest Tracker ageing out its own results; the sample cadence and retention are tunable in Admin → Config.
- ddns-updater — the app card now shows richer per-record detail (provider, IP version, and how long ago each record was last updated), a public-IP-change timeline (when your WAN IP last changed, newest first), and a 90-day failing-record sparkline. A lifespan sampler records each pinned ddns-updater chip's public IP + record totals + failing count over time (ddns-updater keeps no history of its own), so the timeline and trend build up automatically; sample cadence and retention are tunable in Admin → Config. A new "List DNS records" AI / Telegram action lists every record with its provider, status, and last-updated time.
- Proxmox VE per-app integration — admin-pinned Proxmox chips get an expanded stat card (nodes online / total, VMs running / total, LXC containers running / total, cluster CPU + memory utilisation, aggregate storage with shared-storage de-duplication, and the PVE version), sourced from a single `/cluster/resources` call. API-token auth (Datacenter → Permissions → API Tokens → Add; paste the whole `user@realm!tokenid=secret` value; a per-instance "Verify TLS" toggle, off by default for the self-signed cert). AI / Telegram skills: Proxmox status, List VMs, List containers, Start a guest, Stop a guest (graceful shutdown; requires a confirm), and **Reboot a guest** (graceful restart; requires a confirm) — with per-row ▶ Start / ⏹ Stop buttons on the VM and container lists. The card also shows the **cluster quorum** state (green Quorate / red No-quorum, for a real cluster) and the **last-backup age** (with a recent-failure count, from the per-node vzdump task log), both reported by the **status** action too; and the drawer gains a **cluster-resource trend** (CPU / memory / storage % over time) backed by a new local sampler since Proxmox keeps no such history of its own, with two Admin → Config knobs for the sampler cadence + retention. Follows the per-app encapsulation pattern (module + extender + editor / extras partials + catalog template + icon + Test-connection).
- Plex — the app card and drawer now show how many active streams are transcoding and the total streaming bandwidth (when something's playing), each Now-Playing row shows whether it's a Direct Play or Transcode plus its bandwidth, and a new ⏹ Stop button on each stream (and a "Stop a Plex stream" AI / Telegram action) ends a playback session — confirm-gated.
- Tautulli — the app card now draws a 30-day plays-over-time sparkline (like the Tracearr graph) plus a "Plays (30d)" total, each active-stream row gets a ⏹ Stop button, and a new "Stop a Plex stream" AI / Telegram action terminates a session — confirm-gated.
- Release-calendar widget — a new Apps custom-dashboard widget showing upcoming movie / series / album / book releases from your configured Radarr / Sonarr / Lidarr / Readarr services in a modern month-grid calendar. Days with releases show service-coloured dots; click a day to open a floating popover listing that day's titles grouped by media type (Movies / Series / Albums / Books). Each title shows its poster, release time and runtime, a short synopsis, and quick links to open it in the source app plus IMDb / TMDB — Homarr-style. The popover floats above the tile (never cropped, even on a small tile) and stays open so you can scroll a busy day. Month navigation, and only the services you've actually configured contribute (Radarr disabled → no movies). The widget is hidden from the picker entirely when no *arr service is set up. Times follow your Settings → Profile time format. The widget settings also let you set an optional friendly "Open in app" link per service (e.g. a
  reverse-proxy hostname) so the popover's link points at your preferred URL while the calendar data keeps loading from the service's integration address.
- Apps custom-dashboard masonry layout — mixed-height tiles now pack upward to fill the space beside a taller tile instead of every column starting a fresh row below the tallest one, so the board has no awkward vertical gaps. Applies in both view and edit mode.
- GitSync Connector per-app integration — admin-pinned GitSync chips get an expanded stat card (sync pairs / enabled / paused, issue + commit + release mappings, synced refs, unacknowledged alerts, connector version) sourced from its REST API, plus app drawer + AI / Telegram actions: GitSync status, list sync pairs, sync / pause / resume all pairs, and sync / pause / resume a single pair by name. Bearer-token auth (GitSync → API → Create token). Pause actions require a confirm. Follows the per-app encapsulation pattern (module + extender + editor / extras partials + Test-connection). The List-sync-pairs view groups pairs by state (active / paused / disabled) with per-row Sync + Pause / Resume buttons; disabled pairs offer no actions, and each pair shows its destination git-host icon (GitHub / GCSR / Forgejo).
- Manual-update actions for non-Docker *arr apps — Radarr / Sonarr / Prowlarr / Lidarr / Readarr instances that aren't linked to a Docker container/stack get two new actions in the app drawer and via AI / Telegram: "Check for updates" (compares the running version against the latest available on the configured branch) and "Update <App>" (triggers the app's built-in updater, which downloads/installs/restarts itself). The update action requires a confirm. Both actions are hidden for Docker-linked instances, which update through their container/stack instead.
- Grafana per-app integration — admin-pinned Grafana chips get an expanded stat card (Dashboards / Folders / Datasources, plus Users / Orgs when a server-admin token is configured, with the org name + Grafana version as a footnote), sourced from the Grafana REST API. Service-account-token auth (Administration → Service accounts → Add service account token). AI / Telegram skills: Grafana status, List dashboards, List datasources, and Search dashboards (by name). Follows the per-app encapsulation pattern (module + extender + editor / extras partials + catalog template + icon + Test-connection).
- UniFi per-app integration — admin-pinned UniFi chips get an expanded stat card (devices online / total, access points / switches / gateways, connected clients with wired / wireless split, the configured Wi-Fi networks (with their SSID names), Network application version, and a firmware-update count when the console reports pending device updates) sourced from the official UniFi Network Integration API. Device and client lists are fully paginated so large fleets report accurate totals, and devices are classified by their interface shape (radios → access point, ports → switch) so non-standard AP / switch models still bucket correctly. API-key auth (UniFi site → Settings → Control Plane → Integrations → Create API Key; needs UniFi OS 4.x / Network 9.0+). AI / Telegram skills: UniFi status, List devices (grouped by type), Clients (top-10 by usage with a device-type icon, IP address, and — for wireless clients — the Wi-Fi network they're on), List Wi-Fi networks (each with its subnet /
  VLAN / security / band), and Restart a device (by name or MAC;
  requires a confirm). Follows the per-app encapsulation pattern (module + extender + editor / extras partials + catalog template + icon + Test-connection).
- netboot.xyz per-app integration — admin-pinned netboot.xyz chips get a stat card showing the number of boot options (the endpoints catalog) and downloaded boot assets in place, the installed boot-menu version, the web-app version, host CPU / RAM, and a "boot-menu update available" badge when the local menu is behind the latest upstream release. Stats are read from the web-app's dashboard over its socket.io transport (it exposes no plain-HTTP stats API). No authentication needed (just set the chip URL to the web-app root, e.g. http://host:3000). AI / Telegram skill: netboot.xyz status. Follows the per-app encapsulation pattern (module + extender + editor / extras partials + Test-connection).
- Rundeck per-app integration — admin-pinned Rundeck chips get an expanded stat card (projects, total job definitions, executions running right now, server version) sourced from the Rundeck REST API. Auth with a user API token (Profile → User API Tokens; set the chip URL to the Rundeck server, default port 4440; a per-instance "Verify TLS" toggle is available). AI / Telegram skills: Rundeck status, List jobs (with a ▶ run-now button per row), Running executions, Recent executions (the latest runs across projects with their ✅ / ❌ / ⏹️ / ⏱️ status), and Run a job by name (requires a confirm). Follows the per-app encapsulation pattern (module + extender + editor / extras partials + Test-connection).
- RustDesk per-app integration — admin-pinned RustDesk chips get an expanded stat card (registered devices online / total, console users, server version) sourced from the RustDesk Server **Pro** API. Log in with the Pro web-console username + password (set the chip URL to the console, default port 21114; a per-instance "Verify TLS" toggle is available). AI / Telegram skills: RustDesk status, List devices (online-first, with OS + ID), and Users. The open-source RustDesk server has no API, so the card shows a clear "needs RustDesk Server Pro" message there. Follows the per-app encapsulation pattern (module + extender + editor / extras partials + Test-connection). **Follow-up patch:** RustDesk accounts with 2FA (TOTP) enabled are now supported — paste the base32 2FA setup key in the editor (like NPM) and OmniGrid completes the login's two-factor step itself; if 2FA is on but no key is set, the card explains how to add it (or to use a dedicated non-2FA user). Connection failures now give
  an actionable message (point the URL at the Pro web console on port 21114, not the relay ports) instead of a bare "ConnectError".
- FlareSolverr per-app integration — admin-pinned FlareSolverr chips get a stat card showing whether the Cloudflare-challenge solver is ready, its version, the number of active browser sessions, the user-agent it presents, and a 30-day usage trend (peak / average / active-days + a sparkline of open sessions over time, since FlareSolverr itself keeps no history — OmniGrid samples the live session count in the background). No authentication needed (just set the chip URL to the FlareSolverr API root, e.g. http://host:8191). AI / Telegram skills: FlareSolverr status (now includes the 30-day usage summary), List sessions (each with a destroy button), and Destroy a session by id (requires a confirm — any indexer using it will have to re-solve the challenge). Follows the per-app encapsulation pattern (module + extender + editor / extras partials + Test-connection).
- Nginx Proxy Manager per-app integration — admin-pinned NPM chips get an expanded stat card (proxy hosts enabled / total, SSL certificates with a count of those expiring within 30 days, redirection hosts, TCP/UDP streams, 404 hosts, NPM version). Login with the NPM admin email + password (exchanged for a token internally; set the chip URL to the admin UI, default port 81). Supports NPM accounts with two-factor authentication — paste the base32 2FA setup key in the editor and OmniGrid generates the codes itself. A per-instance "Verify TLS certificate" toggle (off by default for NPM's self-signed admin cert) is available too. AI / Telegram skills: NPM status, List proxy hosts (with on/off state + forward target), List expiring SSL certificates (sorted by soonest expiry), and Enable / Disable a proxy host by domain (disable requires a confirm — it takes a site offline). Follows the per-app encapsulation pattern (module + extender + editor / extras partials + catalog template + icon +
  Test-connection).
- Bookmark / app tile favicons — tiles whose icon doesn't match a built-in brand or catalog icon now show the site's own favicon instead of a blank letter / link glyph. OmniGrid fetches the favicon server-side (so it works even when your browser can't reach the site directly), caches it on disk, and serves it from its own address. Private / internal targets are only fetched when the host is one of your configured hosts (so the feature can't be abused to probe your internal network).
- App posters — title posters and thumbnails (across the *arr family, Seerr, Tautulli, Tracearr, Plex, Bazarr and any app that uses the image proxy, plus the release-calendar and AI-sidebar posters) now show an animated **shimmer while they load** instead of a flat grey box, so it's clear the image is on its way; the shimmer clears the moment the image paints (and respects the reduced-motion setting).
- Seerr (Overseerr / Jellyseerr) — the card now shows a **request-fulfilment speed** stat ("fulfilled in ~2.1 days median" — the median time from request to available over recent requests), the drawer adds a **request-state composition** chart (stacked available / approved / declined per day over the sampler window), and a new **Approve all pending** action (card button + AI / Telegram, confirm-gated) approves the whole pending queue in one shot.

### Changed

- **Clearer speed test graphs.** Speedtest Tracker's details show the last tests and the long history as two graphs of the same kind: real dates, download and upload on one scale, ping in a frame of its own, and the figures of the point under the pointer. A failed test is a red mark instead of a drop to zero, and no longer lowers the averages. The long history uses every result instead of a selection of days.
- **A way to clear failed speed tests.** A button opens Speedtest Tracker's own list of failed tests, where they can all be ticked and deleted. OmniGrid can't delete them itself, because the tracker offers no such call.
- **The clock in the top bar says which time it shows.** The city and time zone of your device are under the time, for example "New York · EST". The Clock card names the country too: "Cairo, Egypt".
- **The weather and Prayer Times can follow you.** Turn on **Show the weather where this device is** in Settings → Profile, and the top bar, the Weather card and the Moon card use the place you are in. **Show Prayer Times where this device is** does the same for the Prayer Times card and the assistant. The card names the place its times are for. While a card waits for its first answer it says so, instead of "No data yet". Your browser asks for permission first. If it can't tell, the location you saved is used. Prayer reminders and Telegram keep using the saved location.
- **Admin and Stats pages no longer scroll sideways.** The pages are wider, and a table that still doesn't fit shows each row as a small card with its headings beside the values. Schedules show what a job does under its name and how long it took under its last run, and Sessions name the browser and system instead of a long line of text.
- **The Apps page is new.** Every card now shows the one figure that matters most for that app, such as titles in Radarr, the share of requests AdGuard Home blocked or the battery of a UPS, with a few more beside it and a line where there is a history. Apps with a problem come first, under **Needs a look**, with the reason in words and a **Check again** button. Apps without figures of their own show their response time and recent checks.
- **Apps by host is one row per host.** The host is on the left and its apps are beside it, so you can see at once what runs where and what is failing. A host with one failing app among others that answer is now shown as degraded, not down.
- **Boards are easier to build.** Your boards are tabs. In edit mode you drag a card to move it, drag its edges to resize it, or use the keyboard: arrow keys move, Shift and arrow keys resize, Enter opens the settings. **Add** opens a panel with your apps, widgets and links. Card settings open in a panel beside the board instead of turning the card over, and on a phone it comes up from the bottom.
- **More card sizes on boards.** A card can be small, medium, wide, extra wide or a full row, and one line, short, tall or extra tall. Each size has its own layout, so a larger card shows more rather than the same thing stretched. Every width is a whole number of small cards, so edges line up from row to row, and cards stretch a little to close the gaps that different heights leave. The boards you have keep their arrangement and the sizes you chose, and boards use more columns on very wide screens.
- **Live figures show on app cards unless you switch them off.** Each app instance has a switch for it under Admin → Apps. The full panel with charts, where you had it on, has moved from the card to the app's details, which open when you click the card.
- **App details start with what matters.** A problem is explained at the top, then the figures, then each instance with its ports and recent checks.
- **A softer, calmer look on every page, in both themes.** Cards, tables and dialogs have rounder corners and a light shadow instead of an outline around every box, status labels are soft colours in normal letters instead of outlined capitals, and the filters and switches at the top are quieter, with the current choice raised. On the Custom dashboard, sections are plain headings and the cards have room between them. Tick boxes fit the dark theme. The grey shade along the left edge of every page is gone.
- **Number shortcuts follow the menu.** Cmd/Ctrl+1 to 6 open Stacks, Services, Nodes, Hosts, Apps and History, in the order you see them. Profile is now 7, Stats 8 and Admin 9.
- **Esc works inside the SSH terminal.** While connected it goes to the remote program, so editors such as vim can be used. Close the window with Shift+Esc or its ✕.
- **"Done" replaces "Save" when arranging a custom board,** because every change is stored as you make it. If storing one fails, you are now told.
- **The Hosts and Stacks pages use far less of your computer.** With about 180 hosts, one changed reading made the browser redo the whole list, taking most of a second; it now updates that one row in a few hundredths. Each round of pings used to download every host again; the row is now updated from the ping itself, and only a host that went up or down, or the one you have open, is read again. Nothing is fetched for hosts while another page is showing. In Live mode the rows on screen refresh once a minute, and the others when you scroll to them.
- **The server does less work per check.** The certificate list used for secure connections is read once an hour instead of on every web, Webmin and release-notes check, the database is no longer reopened from scratch between requests, and the app samplers store their results without holding up the pages. History, its exports, notifications and the host charts are read without holding up the pages either, and each stored measurement costs one database write less. The page itself is about 4 MB; it is now compressed once and not sent again while it hasn't changed. SNMP checks use about half the processor time.
- **Clearer pages.** Buttons, sort headings, sections and status marks can be reached and read with a keyboard or a screen reader, faint text is easier to read in both themes, and lists say whether they are loading, empty, filtered or failed. Settings has a section picker on phones. Fields that announced a hint or "Loading…" as their name now say what they are. History can be filtered by any action that occurs in it. The disk trend line is no longer red just because an image is the largest one.
- **A blank SSH password on a host now means "keep the stored one".** Stored passwords are no longer sent to the browser, so there is a **Clear** button to remove one. Exported host files no longer contain passwords either.
- **The Hosts view loads much faster.** The host list behind it, which also reloads after every Save in Admin → Hosts, took about 3 seconds on a fleet of ~200 hosts. It was looking up each host's port scans, HTTP checks and pause state one host at a time — around 600 separate database reads per load. It now reads each of those once for the whole fleet. That took live from about 3 seconds to 1.8; most of what remained was turning the ~1 MB reply into JSON, which was done value by value in Python and is now done in one pass by Python's built-in encoder — about twice as fast again, with exactly the same content. The latest app-probe and HTTP-check results it shows were found by reading back through every stored result for the retention period (about half a million rows over 7 days on that fleet, more with each day kept); each is now a direct lookup of just the newest result, a few milliseconds whatever the history size. The "last OK" times behind each host's provider chips are found the same way; they were worked out again from the whole history every 5 seconds, which made most loads after a short pause about 0.3 seconds slower. The reply now also carries a `Server-Timing` header that splits its time by phase, so a slow load can be traced from a browser's network panel. An app with several ports shows exactly the ports it checks now — a port removed from it no longer lingers with its last result.
- **The whole app stays responsive while the samplers save their results.** Every few minutes each monitoring sampler stored its results — about 400 app-probe rows, a ping row per host, the HTTP checks, SNMP, node-exporter, Beszel, Pulse and Webmin samples, container stats — and recorded every probe's success or failure for each host, all on the same thread that answers the web pages, mostly one write and one commit at a time. On a slower disk each commit held every page and API call in flight until it finished. Those writes now happen in the background, the app-probe results of a whole round in one batch, and the app-probe sampler no longer re-sorts its whole history at the start of every round. Notifications and live updates are unchanged.
- **Admin → Hosts opens and responds faster.** Opening it downloaded the host list and the settings three times each; it now fetches each once, in parallel. Loading, saving, the first keystrokes and paging all do less work, and Admin now builds only the tab you are on — every Admin tab used to be built and kept live in the background, including the full Asset Inventory table. Saving does less too: the Webmin address list is written only when it actually changed (every Save used to rewrite it, which also made your other open tabs reload their settings), and the Hosts view refreshes afterwards without forcing every monitoring hub to be asked again. After a save, only the hosts that changed are drawn again.
- **Admin → Hosts is quicker to work in.** **Ctrl/Cmd+S** saves. Quick filters next to the search — **Disabled**, **No providers** and **Port scan failing**, each with a count — find the hosts that need attention (a disabled host never appears in the Hosts view, which is easy to forget). The tools that change many hosts at once are folded behind **Change many…**, and the "Click to edit" text on every row is gone (hovering a row still says so).
- **A host id can no longer contain spaces.** The id doubles as the fallback hostname for ping and SSH, so "Aqara Hub M3 (Ziad Room)" could never be reached. A new or edited id with a space is refused on save with a suggested fix such as `aqara-hub-m3-ziad-room`. An id already saved with spaces keeps working and shows a hint to rename it — it is not renamed for you, because a host's history is filed under its id. Labels have repeated spaces collapsed, on top of the trimming every field already had. **Load from asset** always produces a usable id, including from an asset whose hostname field holds free text ("Master Bedroom" becomes `master-bedroom`), and an id typed with spaces is flagged as you type instead of only on Save. These notes sit below the row of fields rather than pushing them out of line.
- **When your session ends, UnifiedSSO signs you straight back in.** An SSO user whose OmniGrid session ran out (the 8-hour limit, or an admin ending it) landed on OmniGrid's own sign-in form and had to click through again. OmniGrid now sends them back through their sign-in provider and returns them to the page they were on. While they are still signed in there, they never see a page. OmniGrid stops after two attempts in 30 seconds and shows the form with the reason, so a misconfiguration can't loop. Local accounts still get the normal form, and so does anyone who signed out; `/login?local=1` always shows it.
- **Signing out of OmniGrid also signs you out of UnifiedSSO.** Before, Sign out ended only OmniGrid's session, and the next "Sign in with UnifiedSSO" went straight back in without asking. Sign out now ends the UnifiedSSO session too and returns to OmniGrid's sign-in page. The **Admin → OIDC / SSO** tab can switch this off per provider; it is on for UnifiedSSO and off for Authentik.
- **Your name, email and picture come from UnifiedSSO.** For UnifiedSSO accounts they are refreshed at every sign-in, and a picture removed there is removed here too. They can't be edited in OmniGrid any more; the profile page links to your UnifiedSSO account page instead. The bio stays yours to edit. Authentik accounts are unchanged.
- **Renaming someone's email at the sign-in provider no longer gives them a second OmniGrid account.** SSO accounts were matched by email, so a new email meant a fresh account without the old one's settings, avatar or AI conversation. They are now matched on the provider's permanent user ID, and the email is updated in place. Existing accounts are linked at their next sign-in. This applies to Authentik too.
- **OmniGrid's registration with UnifiedSSO carries its addresses and logo.** Self-registration now sends OmniGrid's Internet and LAN addresses, so it gets a tile on UnifiedSSO's **My apps** page. It also sends the address to return to after signing out, and the OmniGrid logo. Both addresses can be set in **Admin → OIDC / SSO**. OmniGrid keeps the registration's management token, so **Update registration** can re-send these later without creating a new client. A client registered by hand, or by an older OmniGrid, has to register again once to pick them up. This follows version 1.22 of UnifiedSSO's integration guide.
- **Every library moved to its latest release.** In the browser: the interface framework (Alpine 3.17.6), dialogs (SweetAlert2 11.26.31), styling (Tailwind 4.3.5) and the country-flag icons (7.10.0). On the server: Python 3.15 (from 3.14) and every package it uses, including the web framework, the web server, encryption, passkeys, SSH and SNMP. The lint tooling moved too, including the next major version of the stylesheet linter. Nothing about how the dashboard looks or behaves is meant to change. The front-end dependency audit reports no known vulnerabilities; the ones it had found were all in development tools that never reach the server or the browser.
- **A read-only role can now read a service's or container's own log.** Finding out why an app stopped answering meant someone with an admin session running `docker service logs` by hand, because `GET /api/service/{id}/logs`, `GET /api/container/{id}/logs` and `GET /api/item/{id}/diagnose` all refused a read-only API token. They now sit beside `GET /api/logs`, so a read-only client can see the app's last output and the diagnosis itself. They only read; every write is still admin-only.
- **A read-only role can now read the Apps aggregate.** `GET /api/apps` asked for an admin session, so a read-only API token got a 403 on the one endpoint that names which apps are down, and diagnosing the Apps badge meant asking an admin. It now sits with the hosts and items reads; every secret in it is already reduced to a `*_set` flag. The per-instance list behind the admin editor stays admin-only.
- **A download in progress shows how long it has been going, and an expanded stack no longer shows the same chip twice.** The "Updating · downloading image" chip had nothing to show beyond that, so a slow download looked frozen; it now reads "downloading image 42% · 120 MB / 290 MB" with a thin bar filling alongside, refreshing as it goes. (Swarm's fetch job reports no figures of its own, so OmniGrid reads the bytes from a second pull of the same image that attaches to the node's download; if that gives nothing, the chip falls back to "downloading image · 4m 10s".) Separately, a stack's header and its rows each carried the same chip, which doubled the clutter on every update; with the stack expanded the rows show it and the header stays quiet, and collapsed it appears on the header as before.
- **Updating a service no longer takes it down while the new image downloads.** Swarm stops the running container *first* and downloads the new image *afterwards*, so on a slow connection the whole download was an outage — a Tracearr update stopped a working service and then spent over half an hour fetching a ~400 MB image before it could start again. Now every update, recreate, retag and rollback fetches its images onto the right node **before** anything is stopped; by the time the swap happens the image is already there and it's an ordinary restart. If the fetch fails or runs past the new **Image pre-pull limit** (Admin → Config, default 30 minutes), the operation stops with the running service left exactly as it was, and tells you so. The update takes as long as the download before it swaps, but your service stays up the whole time — and you can see it happening: the stack, each of its rows (Stacks, Services and Nodes views) and the drawer show an **Updating · downloading image 12/30** chip with live layer progress, then *switching over* and *waiting for it to start*. It shows in every open tab and survives a reload, and hovering it shows the image, who started it and how long ago. Restarts, removals and rollbacks get the same chip, and a rollback in progress now disables that service's buttons like any other operation. On a Swarm, the download is done by the node itself through a short-lived **`omnigrid-prefetch-…`** job you'll briefly see in Portainer — it never runs anything from the image and is removed as soon as the image is there. Downloading through Portainer directly didn't work behind a reverse proxy: it cut any download longer than 90 seconds, so every slow update failed before it started. (On a Swarm the chip shows *downloading image* without a layer count, since Swarm doesn't report one.) If an update **fails**, the row no longer just goes back to "Update" as if nothing happened: a red **✗ Update failed** chip stays on the stack, its rows and the drawer — hover for the reason — until the next attempt. And a second update of something already being updated is refused with a message saying who started the first one and when, whether it comes from another tab, the assistant or Telegram. Rollbacks fetch the exact image they ran before rather than whatever its tag points at now. Images from a registry you've stored under Admin → Registries are fetched with those credentials; for any other registry that refuses the advance fetch, the update carries on the way it used to and says so.
- **Large-fleet rendering and refreshes are lighter.** Inactive top-level views and settings/stat tabs are no longer kept in Alpine's reactive graph, only the active Hosts desktop or mobile layout mounts, and repeated item, stats, host, and sparkline requests are coalesced instead of overlapping. Stats and host updates now reconcile in place, while unchanged nested rows keep their existing DOM. The dashboard keeps the same views, filters, drawers, and live-update behaviour with less redraw work.
- **The Update confirm opens with its release notes already there.** It used to open on "Loading release notes…" and make you wait out the lookup — the registry, then GitHub — for an update the dashboard had usually known about for hours. The notes are now fetched in the background the moment an update is found: the server looks them up when its scan spots the new image, and the browser picks them up as soon as the list shows the update, so by the time you click they are normally just rendered. You will only see the spinner for an update that appeared seconds ago. It is careful with GitHub's hourly allowance: each new image is looked up once, a lookup that finds nothing is not retried in the background, and a browser asking at the same moment as the background lookup shares it instead of doubling it. Notes are tied to the exact image being offered, so a second push to the same tag fetches fresh notes rather than showing the previous ones.

- **A machine client with an API token can now fetch the dashboard page itself, not just the data behind it.** The page was gated on the browser session cookie alone, so anything holding a valid token — a monitoring script, a health check, anyone verifying a deploy — was redirected to a login form it has no way to complete. That mattered more than convenience: the page is assembled server-side from partials, and when that assembly goes wrong its failure mode is to drop the missing pieces silently, leaving one line in the log. Fetching the assembled page is the only way to see that, and it was the one thing a token could not do. Access is unchanged in substance — a token holder was already able to read the data the page displays, and the page itself is markup with none of it baked in; an invalid or absent token is still turned away exactly as before.

- **The trend graphs in an app's drawer now say what they are showing.** They drew a shape and nothing else — no scale on the side, no baseline, no indication of how far back they went — so a rising line told you something had grown but not from what, to what, or over what period, and a total printed beside the chart could not be related to any point on it. Each one now carries the value at the top and bottom of the plot, in that chart's own unit, and says which end is the oldest reading. 70 charts across 31 apps have it. The one remaining unlabelled frame is the small-tile speed-test sparkline, where a chart 32 pixels tall genuinely has no room for tick text — every tile size with the space for it shows the labelled chart instead. A confidently wrong axis is worse than the blank one it replaced, which is not hypothetical: the first attempt labelled every chart's floor as zero, and most of these charts do not start at zero. On a disk-space chart that never drops below 4 TB it would have drawn a floor the line never approaches.
- **The speed test's long-term trend was drawing its download and upload lines at different scales.** Both are megabits per second, but each was stretched to fill the plot against its own highest reading — so an upload a fifth the size of the download still climbed to the top of the chart, and the two lines tracked each other as though the connection were symmetric. They now share one scale, so the gap between them is the real gap, and the chart carries a proper axis: megabits on the left, ping in milliseconds on its own axis at the right, and the dates it spans along the bottom. That is the same treatment the recent-tests chart in the same drawer already had. A test now guards every app's charts against the same mistake — several lines in one frame each scaled to themselves.

- **The samples chart shows weeks at 90 days, with dates you can read.** It drew a bar for every day while leaving room for 13, so the dates ran into each other. West of Greenwich every bar was also dated a day early.
- **The assistant knows your whole fleet when you ask how things are going.** It was given details of 30 hosts, chosen by name, and could miss the fullest disk. It now gets the fullest and busiest of all of them, how long a host has been silent instead of the age of its last stored reading, and the hosts' uptime, which never reached it. It gives times in OmniGrid's time zone (Admin → Schedules) instead of UTC, and lists inside lists are shown as such. The Telegram assistant gets the same.
- **See a link's icon while you type it.** The link form and the settings of a link show the icon it will have and offer the ones that match what you typed. There are also 78 general ones for things without a logo, such as phone, router, camera, car or door, all in one style (FTTH, 5G, VDSL, mail and database were redrawn to match); other words find them too ("voip" finds the phone).
- **What you add to a board comes into view.** A new section, app, widget or link was added out of sight at the end, as if nothing had happened. The board now goes to it and marks it for a moment, and a new section's name is ready to type.
- **App cards stay still when you point at them.** The button that checks an app again used to push the name aside as it appeared, and the card seemed to lift.
- **Dragging a card on a board puts it where you drop it.** Dropping a card on the next one left it where it was, and dropping it on itself sent it to the end of the section.
- **A brand name works as the icon of a link on a board.** Typing `plex` was saved as the address `https://plex`, which is no picture.
- **Paired lines in one graph now share a scale, so the gap between them is the real one.** Wherever two lines of the same kind were drawn together, each was stretched to fill the frame against its own highest point — so they tracked each other no matter how far apart they actually were. UniFi showed a handful of wireless devices climbing as high as the entire client count; qBittorrent's upload sat level with a download many times its size; Prowlarr's grabs matched its queries; ddns-updater made a single failing record look like every record was failing; and the speed test drew an upload a tenth the size of the download at the same height. Each of those pairs is now measured against one scale. The speed test's ping keeps its own, because milliseconds and megabits are not comparable and pretending otherwise would be a worse distortion than the one being fixed.

- **A read-only API token can now read the logs and the AI call log.** Those were admin-only, so a read-only token -- which is the right shape for an automated or assistive client, since it cannot change anything -- could see every host's telemetry but not the logs explaining why a host was failing. That is backwards: the diagnostic is the part a read-only client is for. Everything that WRITES, including clearing the log buffer, stays admin-only. **Follow-up patch:** one read had been missed and the sentence above was ahead of the code — the live-log view itself still refused a read-only token while the three log-FILE reads beside it allowed one, so the same token could download a whole day's log from disk but not the much smaller in-memory tail of that same content. The protection was inverted rather than merely inconsistent. The live view now matches its neighbours; clearing the buffer is still admin-only.
- **Docker node Troubleshoot now tells you which problem you have.** When it could reach the node but not the Docker socket, it used to list both possible causes and ask you to go run `ls -l` and `id` yourself. It now checks over the connection it already has and says which one it is — socket missing, permissions (naming the actual group, and both ways to fix it), or a daemon that is not listening. It only looks; it never changes anything on the node.
- **App cards — cleaner, borderless stats.** Every app's stat panel on the Apps page now renders flat — no tinted accent box around the numbers — matching the neater Speedtest card look. The host drawer keeps its boxed detail panels unchanged.

### Fixed

- **One bad date can't empty the release calendar's list.** A release whose date can't be read is left out, and the others stay.
- **Confirm popups open smoothly and stay put.** Pressing **Update stack** opened a popup that jumped while it was still moving in, as the release notes arrived, and the page behind it snapped in and out of a blur. After you confirmed, the screen was empty while the saved copy was checked, and then a second popup came in. Popups now fade in quickly, with one size from the start. The check starts when you press Update, and if it finds something, the question appears in the same popup. Cancel and Escape work while it runs, and the list of what would change is no longer laid out in broken columns.
- **Every update warns you before it changes more than you meant.** Only **Update stack** compared the copy saved in Portainer with what is running. The button of a single service, which redeploys its whole stack, now does too, and so does updating several things at once: one list shows the stacks that differ, and you can update only the others. An update started through the assistant asks the same question inside the chat, in autonomous mode too. Telegram's `/update` lists what would change instead of starting: answer with `/update <name> anyway`, or `/update all others` for only the stacks that don't differ.
- **A port link opens where that port answers.** For an app with a reverse proxy's address, the link for port 443 opened the app's own host, where that port is closed. It now opens the app's address; the other ports still open on the host.
- **An empty graph on a host's page says why it is empty.** For a host that is down, every graph kept saying "Collecting data…", which would never end. It now says that no ping got a reply, or that the host sent no readings. "Collecting data…" is left for a host that answers and has just been added.
- **The ping graph shows the time a host was down.** Over more than two hours, stretches without a reply were left out, so the line ran on across them and the packet loss came out too low.
- **The button to Speedtest Tracker's failed tests shows up.** It was missing for an app entry with no web address of its own, which is most of them. It now uses the port that opens in the browser.
- **An app can have the address of its reverse proxy.** With a URL filled in, OmniGrid looked for all the app's ports on the machine behind that URL, so an app behind a proxy showed as down. The ports are now checked on the app's own host. Only the port that belongs to the URL is checked at the URL.
- **Lines in the app graphs are even.** In a stretched graph, steep parts of a line came out several times as thick as flat ones.
- **Posters appear much faster.** The release calendar and the lists of Radarr, Sonarr, Lidarr, Readarr and Seerr loaded each poster in full size to show it as a thumbnail. They now load a small one, and the full one only where a site has nothing smaller.
- **Speedtest Tracker shows your latest speed test.** OmniGrid asked for results without an order and was given the oldest, so the card, its averages, the assistant and Telegram could show a test from long ago. The long-term trend stayed empty for the same reason and fills up again after this update.
- **An app card with many hosts no longer draws over its own figures.** The squares, one per host, get smaller when there are many and stay in their corner.
- **The response time chart keeps a place for every day.** Days without an AI call were left out, so two days weeks apart stood side by side. They are now empty places, and the table below still lists only the days with calls.
- **AI costs are right again.** Newer models, such as Gemini 3.8 Flash, had no price in OmniGrid and showed as $0.0000, and several Claude and Gemini models were counted at an old price. The price list is current, knows prices that change on a date or for long prompts, and counts Gemini's thinking. The calls already stored are worked out again once. A model without a known price shows "—" instead of $0.
- **Dates on the Stats charts say what a bar covers.** A bar for a week was named after its first day only; it now shows both ends, such as "23/12 – 29/12", and the newest bar always has its date. Days start at midnight in OmniGrid's own time zone instead of UTC, and the 24-hour network chart shows hours. The samples chart also says that most samples are deleted after some days, which is why its older bars are nearly empty.
- **Today's network traffic is no longer shown too low.** The figure for a day that had just begun was divided by the whole day.
- **OmniGrid no longer hangs after several page loads over plain HTTP.** Pages you had left kept their live-update connection, and a browser allows six to one address. This only happened when OmniGrid was opened directly, not through a proxy with HTTP/2.
- **Prayer Times uses the whole page.** Its fields stopped halfway, and so did the introductions of several other admin pages.
- **Pulse works again with its version 6.** Pulse changed the format of its data, and OmniGrid read every figure in it as zero while still showing Pulse as working. CPU, memory, disk, network, uptime, load and system details are read again. If Pulse ever answers without any figures OmniGrid understands, it is now shown as failing, with the reason.
- **The Hosts page opens with current figures.** CPU, memory and disk used to start from the last time somebody opened each host, sometimes days ago, until the row had refreshed. They now start from the background readings, which are a few minutes old. The "last OK" times of Beszel, Pulse and Webmin follow those readings too.
- **Release notes for images in your own registry.** They could not be read when the registry's certificate comes from your network's own certificate authority. OmniGrid now also trusts the authorities installed on the server, and follows the **Verify TLS** switch in Admin → Registries. The text of the notes shows for projects on GitHub; for a project hosted elsewhere you get a link to it.
- **A much smaller log.** Two Pulse lines were nearly two thirds of everything written, and a Beszel hint that promised to appear once came back all day. Both now appear only when something changes. Slow-query warnings name the part of OmniGrid that was slow in cases where they named a file of Python itself.
- **A host's disk chart and disk forecast now follow the disk its page shows.** Where two sources measure a host, they often count different disks, and the chart always used one of them: a NAS that is 73 % full had a chart at 0.1 %, and most servers had one about 5 points too low. The chart, the forecast and the arrow for an unusual disk value now all use the source the page uses.
- **The arrows for an unusual CPU, memory or disk value now appear on the Hosts page.** ▲ means higher than usual for that host, ▼ lower. The page's colour key explained them, but the readings behind them were never collected, so none was ever shown. They appear only when a value is clearly unusual: at least 5 points away from what is normal for that host, which you can change under Admin → Config ("Host baseline minimum difference"). Each value is compared only with earlier readings from the same source: two sources often count different disks, which first gave a few hosts a wrong arrow. Hover over an arrow to see the normal value.
- **Save in Admin → Hosts stores your changes once.** The page froze for a moment after a save, and each extra press in that time stored the whole list again, so a few presses left many "Update hosts config" entries in History. Saving with nothing changed now says "Everything is already saved." and stores nothing, and each History entry names the hosts that were added, removed or changed.
- **A job cut off by an OmniGrid restart is no longer lost.** Open pages kept the old version from shutting down properly, so it was killed: an update that was running left no History entry and its download job stayed behind. It now shows in History as interrupted, the download job is removed, and a container that was being replaced is put back.
- **The numbers on the Prayer Times page are saved.** Changing the reminder's lead time, or any of the other five, said "saved" and kept the old value.
- **Four settings that couldn't be changed in the app are now under Admin → Config:** how many days and how many readings decide what's normal for a host, how long to wait before the "backend unreachable" banner, and how long an update check is reused.
- **Containers on a directly connected Docker node no longer disappear for a few seconds at every refresh.** OmniGrid showed the Portainer part of the list first and added those nodes afterwards. With no Portainer set up, the whole list went empty. Two refreshes at the same time could also list the containers twice.
- **A port scan of a switched-off device is no longer logged as an error.** Phones, tablets and plugs that were off or away during the nightly scan each left a red line in Admin → Logs. The line now says that nothing answered, and why that can be.
- **An app action that failed no longer says it worked.** When an app refused a request, answered with its login page, or couldn't be reached, some actions still reported success: approving requests in Seerr, starting or cancelling jobs in Tdarr, restarting a service in OPNsense, deleting boot files in netboot.xyz, and others. They now say what went wrong and what was done before it failed. A number that couldn't be read shows as unknown, not as 0.
- **Removing or stopping something needs its name.** Asking an app to remove a film, stop a virtual machine or restart a service could pick one with a similar name. OmniGrid now acts only on the exact name or number, and asks which one you mean when two fit. A film called "1917" is found by its title.
- **The assistant acts on what you asked for.** The host, tag or item it chose was often dropped, so the action asked for a host or did nothing. "Update all stacks" could turn into an operating system update of a machine. Its second lookup is now used in the answer.
- **The assistant's lookups find what is there.** It answered "no errors" while the log held over a thousand warnings and errors, because it read only the last few minutes, and it couldn't read the history of memory or disk use at all. Host names now work as well as ids, and reading a week of logs no longer holds up the rest of OmniGrid.
- **A dropped connection to the AI service is tried again.** Only an overloaded service was retried before. A reply that was blocked says why, and the usage page counts every request behind an answer, under the provider that gave it.
- **Telegram replies arrive.** A long reply, or one with formatting Telegram can't read, was lost without a word, and answers could land in another chat's topic. Long replies are now split, answers go back to where you asked, and a command that restarts or removes something is ignored when it arrives late, for example after OmniGrid was down.
- **Alerts reach every Telegram chat.** With a topic set, a chat without that topic got nothing; it now gets the alert in its main chat. Testing a notification template reports a channel that failed instead of always saying it was sent.
- **Webmin reports what it knows.** An update count or a disk list that couldn't be read showed as "0 updates" or no disks, and a machine that didn't report its free memory showed as full. A wrong password is now tried once and then left alone for a few minutes, so the account isn't locked.
- **A volume that is mounted twice counts once.** A NAS that lists its data volume under two paths showed too much space and too much of it in use: 84 % for a volume that is 72 % full.
- **Switches and printers no longer show a false 100 % CPU.** An SNMP device that has no CPU reading was shown as fully busy all the time. It now shows no CPU value. A 100 % shown before the update can stay, marked as old, for up to a day.
- **A host keeps its charts while its Beszel agent is silent.** A host measured only by Beszel lost its CPU, memory, disk and network charts as soon as the agent stopped reporting, although the readings were stored.
- **Free memory of SNMP devices leaves out swap.** A device with 2 GB of memory and 1.4 GB in use could show 2 GB free.
- **`/weather` shows sunrise and sunset with WeatherAPI.com too,** in your own clock format.
- **CPU and memory history has no more false flat lines.** With no page open, OmniGrid stored the last numbers it had seen again and again instead of measuring. It now measures for itself, and a reading that couldn't be taken shows as a gap in the chart, not as zero.
- **Busy network hours are recorded.** A NAS or server that moved more than about 450 Mbit/s for a few minutes lost exactly those readings from its chart.
- **One slow answer from Portainer no longer empties the list.** When some of its answers failed, stacks could disappear or lose their services until the next refresh. The last good answer now fills in for the missing part.
- **A machine that is down stops adding to its charts.** Its last numbers kept being stored as if they were new. Long history ranges also show the newest readings; they could end days ago.
- **Finished jobs and nodes taken out of service aren't shown as faults.** A job that ran and ended, or a service whose node is drained, no longer counts as degraded.
- **A web address that never stops sending no longer blocks the web checks.** One endless page could hold up the checks of every other host.
- **Prayer reminders arrive, with the right time.** A reminder that couldn't be sent is tried again, the minutes left are the real ones, and Isha after midnight is no longer placed a day early.
- **Testing alerts tells the truth.** The test reports which channel failed and why. It used to say "sent" whatever happened. Testing the ping check also works again right after a failed one.
- **Saving works again on the Pulse and node-exporter pages.** Every save of the Pulse page was refused, and the web addresses entered per node were dropped without a word.
- **The assistant never acts on whatever happens to be open.** If it named an app or container that OmniGrid couldn't find, a restart or removal went to the item in the open side panel. It now says that nothing has that name, and asks for a full name when several match.
- **The update window of a Docker Compose stack lists only that stack.** It listed every container outside Portainer as affected.
- **A weather card shows the city you name.** With a location but no coordinates, the card showed the weather where you are under the name you typed. The city and country are now enough, such as "Cairo, Egypt", and the card says so when the weather service doesn't know the name. Services guess at a misspelled one, so the card names the place that was really found: "Cairoo, Egypt" shows "Egypt, Arkansas".
- **Telegram's `/update confirm` needs a name.** Sent without one, it updated an item when only one was waiting.
- **Weather cards with their own place stay current,** use the unit from your profile, and refresh when you press the button. They were loaded once and never again.
- **Closing the terminal window while it is still opening no longer signs in to the machine,** and a session that ends late can't disturb the one you opened after it.
- **CPU lines on the Nodes page no longer zigzag.** Some moments counted every container twice.
- **A busy database no longer freezes every page or refuses your sign-in.** Saving settings, marking a notification as read, port scans, scheduled jobs and nearly every other change waited for their turn to write while all pages stood still. So did the note of when you were last seen, and an API token could then be refused as wrong. All of it now happens in the background, two changes made at the same moment are both kept, and a finished update waits for its History entry instead of losing it.
- **A registry that doesn't answer no longer turns healthy items into errors.** One lost answer marked an up-to-date app as an error until a later refresh, and held up the whole refresh for a minute. OmniGrid now gives each check 10 seconds, asks once more, and then keeps the last result for up to 24 hours; the item's details say so. A registry that refuses, for example because of a missing password, still shows as an error, now with its reason. Both times can be changed under Admin → Config.
- **A new install gets all its default schedules.** The Swarm agent health check and the sample cleanup (added switched off) were never created: OmniGrid locked its own database while adding them, and lost a few seconds on each start and refresh trying again. If your install is missing them, they appear after this update.
- **The container list no longer stays out of date after a cleanup, update or restart.** If the action finished while the list was being refreshed, the old list counted as fresh, so removed containers could stay listed for up to 15 minutes. The list is now read again right away.
- **A dead host is now really paused.** A host whose node-exporter stopped answering was shown as paused, but OmniGrid kept checking it every few minutes and logged an error each time. The checks now stop after the set number of failures, or after the **Host sampling pause window** (15 minutes by default), which had stopped working. They start again when you press **Resume**; until now such a host came back by itself.
- **Restoring a damaged or wrong backup file no longer wipes your data.** A backup whose database was empty, damaged or from another program was copied over the live one. It is now checked first and refused with the reason, and nothing changes.
- **Pruning now works on a node OmniGrid reaches directly.** It went through Portainer, which can't reach such a node, so the scheduled prune cleaned nothing there and the Prune button was refused. It now uses the node's own connection.
- **On a phone, a running update no longer hides the name of what it updates.** The progress label has its own line under the name, on Stacks, Services and Nodes, and no longer runs under the button. On Services, the "Update" tag makes room for the name while the update runs.
- **On a phone, messages no longer cover the Save button.** They now appear below the header. The next tap used to land on the message's copy button.
- **An app whose check is switched off is no longer "degraded".** It reads "not checked", says why, and doesn't count in the red badge on Apps. An app is degraded only when some of its instances are down and others are up.
- **qBittorrent 5.2 and newer show their data again.** They answer a successful login in a new way that OmniGrid took for a failure.
- **Scheduled port scans skip hosts you have disabled.** They were still scanned on every run, always failed, and went first in the queue ahead of the hosts that do answer.
- **Saving an admin tab no longer resets its advanced numbers.** Opening Public IP, Prayer Times, SSH, OIDC, Portainer, Assets or a backup tab directly left its timeouts and intervals unloaded, and saving there put them back to their defaults.
- **Searching History finds what you typed.** It searched for the text as it was one keystroke earlier. It also looks at the action and the user now, so "update stack" or a user name finds its entries.
- **Quick taps on a phone are no longer lost.** Ticking two boxes or pressing two buttons within a third of a second dropped the second tap.
- **"Skip to main content" is back for keyboard users.** The link had no text, and showed as a blue speck in the top corner.
- **A host that stopped answering no longer keeps showing "up".** It kept the last state it was seen in. It now reads "down" or "unknown", and its last readings are marked as old. The Hosts list says so from the first moment too, instead of "up" until the host's details load.
- **Failed actions no longer report success.** A stack update refused by Portainer, a host reboot that couldn't be sent, a prune that failed on a node and a scheduled run that was skipped now say so. An action interrupted by a restart of OmniGrid is shown as interrupted.
- **A failed container update no longer leaves you without the container.** The old one was deleted before the new one was created. It is now set aside, put back if the new one can't start, and deleted only once the new one runs.
- **Saving hosts no longer undoes other changes.** Save sent back an old copy of each host's apps, so an app added or removed meanwhile was reverted, and it dropped the host's port-scan settings. Anything typed while a save was running was lost. An app edited from an out-of-date tab could change its neighbour; that is now refused with a request to reload. Duplicating a host gives the copy the next free number, because sharing the original's number blocked the save.
- **Restoring a backup works.** It failed on the usual server setup, and where it went through, recent changes could come back on top of it. Restored settings now apply at once, without a restart.
- **Settings are saved completely or not at all.** A save that failed halfway could store some fields and still say it had worked. Clearing a stored password takes effect at once.
- **Importing a configuration snapshot applies at once,** and a snapshot that lacks a section no longer empties that section.
- **One bad reply from a monitoring hub no longer pauses it for every host.** Hosts you paused yourself are left out of scheduled port scans too.
- **Network totals count each byte once.** On machines with bridges, bonds, VLANs or tunnels the same traffic was added up several times, so these totals drop to the true figure. Webmin uptimes such as "3 days, 4:05" and sizes such as "1,024 MB" are read correctly.
- **Adding a host in Admin → Hosts works again.** A newly added row folded shut as soon as you typed the first letter of its id, so the rest of what you typed went nowhere: the host was saved with a one-letter id, or seemed never to have been added. A new row now stays open until you close it. Two related editor bugs are fixed too. A duplicated row now gets its own identity instead of sharing the original's, which could make the two display as one. A new row also no longer vanishes when the search box has text in it: before, the filter hid it, so it could not be filled in, and Save then dropped it as empty — "I add it, save, and it isn't there". It now stays visible until saved, whatever the search or quick filter. Removing a row you have only just added clears "Unsaved changes" again. And **Fill from asset** puts the asset's IP into the address field (it used to go into a field that was never saved) and, for an asset with no hostname, makes an id like `aqara-camera-g100-office-room` instead of copying the full name.
- **Testing a newly added host no longer spins forever.** Clicking **Test** on a host that hadn't been saved yet ran an SNMP check against its address even with SNMP unticked — the test only looked at the saved copy of the host, and a new one has none — so the button sat on "Testing…" for up to 50 seconds. The test now follows the SNMP box as it is on screen, saved or not.
- **Changing a host's custom number no longer makes the row jump.** The row used to leap to its new position — often onto another page — the moment you clicked elsewhere. It now stays where it is while you edit, with a note that it moves when you save; Save re-sorts the list and takes you to the row in its new place.
- **A brand-new install can create its database again.** A fresh install stopped at its configuration-error page with "no such column: actor", and once past that, the built-in Apps catalog came up empty ("database is locked"). Both are fixed; existing installs were never affected.
- **The SSH terminal fills its window.** Under the prompt sat a black block with a light strip on its right, and the session used fewer rows and columns than the window had room for. The terminal now measures the font as your browser actually draws it and fills the window in the terminal's own colour.
- **Hosts inside a group are listed in custom-number order.** Hosts with the same status were sorted by display name, so in a group such as "Routers" #2 could appear above #1. They are now ordered by status, then custom number, then name. Hosts without a number come last.
- **The SSH terminal tells you why a login failed, instead of "Session expired".** When the target host refused the SSH login, the terminal said "Session expired — please reload and sign in again", which sent you to fix the wrong thing. It now shows the host's actual answer: which user was refused, and whether the per-host, group or global password (or a key) was tried. The same goes for every other connection error the server can describe, such as the retry pause after a failed login. These failed attempts now appear as failed in the logs rather than as successful sessions. A long message now wraps onto more lines in the terminal header, instead of running under the Reconnect and close buttons and off the edge of the window.
- **A failed single sign-on no longer leaves you on a raw error page.** Loading the sign-in return address a second time — a refresh, back / forward, a restored tab — showed `{"detail":"Missing OIDC flow cookie (did the flow time out?)"}`, because the one-time token for that sign-in had already been used. If you are already signed in, that now takes you straight into OmniGrid; if not, you land on the sign-in page with a note to sign in again. Every other way the return step can fail now also comes back to the sign-in page with a readable reason instead of JSON: the provider refusing or the user cancelling, the provider being unreachable, or the token being rejected. Each case is logged under `[oidc]` in Admin → Logs.
- **Older Cisco switches accept OmniGrid's SSH again: port bounces, reboots and commands work.** Since 30 November every SSH action against a Cisco SG300 failed straight after a successful login, reported as "SSH connection closed". The image rebuilt that day had picked up a new release of OmniGrid's SSH library (asyncssh 2.24.2). That release refuses any device that limits its packets to under 1024 bytes, and the SG300 limits them to 128. OmniGrid now accepts the small size again. The library is pinned to an exact version, so a rebuild can no longer change it silently.
- **A port bounce run by the AI assistant in Autonomous mode now reports its outcome on the reply.** The reply said "Bouncing interface gi42 …" and then nothing more: no "in progress", no "back up", and no failure. Only the confirm-first path followed the bounce, because the reply and the action used two spellings of the same action name and were never matched. Autonomous and slash-command runs now show the same live status, including the error when the bounce fails. Other actions the assistant runs in Autonomous mode also get their "Ran:" marker back.
- **The "investigate?" prompt above the AI assistant's input box looks like a prompt again.** It had no styling at all, so it showed as a stray lightning icon on one line and large plain text with a bare "×" below it. It is now a single amber row, or red for an error, with the dismiss button at the end. It also no longer repeats a host the notification already names ("switch52mp01 (switch52mp01)").
- **A switch that lets OmniGrid log in and then drops the session gets a useful error.** It used to read "ChannelOpenError: SSH connection closed". It now says the login worked, so the password and network path are fine. The cause is then either the device refusing the session (for example a full SSH session table), or OmniGrid's SSH library rejecting the device's reply. The message names the switch commands to check.
- **OmniGrid now comes back by itself after the Docker host restarts.** After a reboot the service stayed at 0/1 until someone ran `docker service update --force` by hand: the reboot stops the container cleanly, Swarm counts that as a finished task, and the old restart rule (`on-failure`, five tries) never replaces a finished task. The stack now restarts it after any stop and keeps trying, instead of giving up after five attempts. Takes effect with the next deploy.
- **An image you just updated no longer shows "Update" for up to ten minutes.** The registry's answer for a tag is remembered for ten minutes, so pushing a new build and then updating the stack left the cached, older answer in place and the freshly updated service read as out of date. An update now makes the next check read the registry afresh for every image it pulls.
- **"What's new" no longer sends a self-hosted image to GitHub.** When an image carried no source label, OmniGrid guessed a GitHub project at the same `owner/name` path as the image. That guess is meant for Docker Hub images, but it ran for every registry, so an image from your own registry such as `git.example.lan/owner/app` showed a link to `github.com/owner/app` — a different project, or none. The guess now applies to Docker Hub images only; a self-hosted image shows a link only when its image carries an `org.opencontainers.image.source` label.
- **A Beszel Agent running in WebSocket mode no longer shows as down.** An agent that connects out to the hub listens on no port, so the chip's port 45876 check was refused even though the agent was healthy and the hub reported the host up. When that port check fails, a Beszel Agent chip now takes the Beszel hub's own status for the host (matched by the host's Beszel name) and shows up if the hub says so. A genuinely stopped agent still shows down, since the hub then reports it down too.
- **The Forgejo card now says why Forgejo refused its token.** Every refusal read "check the Forgejo token", whether the token had been deleted, lacked a permission, or the instance had been made private and wants one. The card and the Test button now include Forgejo's own reason, such as "access token does not exist" or "Only signed in user is allowed to call APIs", and the log no longer tells you to check the URL when the problem is the credential. Forgejo echoes the rejected token back in its error text; that is masked before anything is shown or logged.
- **Removing an app chip no longer hands its probe history to the chip behind it.** Chips are identified by their position on the host, and so is everything stored about them. Deleting one renumbered the rest, and each took over the stored results of the one before — after Readarr was removed, a healthy Veeam Agent on the same host showed as down, with Readarr's connection error, until its next probe about five minutes later (and its history charts kept the mix-up for good). Unpinning now deletes the removed chip's stored history and moves every later chip's with it.
- **The red badge on Apps now tells you which apps it counts.** It adds down and degraded apps together, but its tooltip showed only a number and the page's Degraded filter showed degraded apps with no instances in them, so there was no way to see what was wrong. Hovering the badge now names the apps, the Apps page has a **Problems** filter holding exactly the badge's set, and a degraded app lists the instances that are down.
- **"Why did it fail?" now shows the error behind a Python crash.** For a service that crashed with a traceback, the panel listed the line `Traceback (most recent call last):` once per restart attempt and nothing else, so the actual exception was never shown. It now shows the last traceback in full, ending with the exception that raised.
- **The offline and degraded counts on a stack header no longer wrap out of line.** In a narrow Health column the second count dropped to its own line and stayed indented under the first. They now sit in one wrapping row with an even gap, so a wrapped count lines up with the one above it.
- **When an image can't be checked for updates, the log now says why** — a timeout, or the answer the registry gave. The line used to end after the image name, or was missing.
- **A container whose image reads `docker.io/ghcr.io/…` is no longer marked ERROR.** Some deploy tools (the Komodo containers on one node were an example) prefix every image with `docker.io/` even when it already names its own registry. OmniGrid asked Docker Hub for a repository that can't exist and showed ERROR on a healthy container. A Hub namespace can never contain a dot or a port, so the inner host is now read as the registry and the update check runs against it. Recreate and update fetch from that registry too, instead of failing with "pull access denied".
- **The Telegram assistant remembers the conversation and no longer answers with a promise.** Each message used to reach it alone, so "from our previous commands, what's the port for that switch?" or a bare "And?" had nothing to refer to and got a generic fleet summary; it also sometimes replied "Let me check the logs…" and then did nothing. It now sees the last few turns of the same chat (kept in memory for 30 minutes), and a reply that only announces a lookup without running it is retried once so the lookup actually happens.
- **Leftover containers from a replaced image showed a red ERROR, and their long image text ran under the Health pill.** After an update, Swarm leaves exited task containers behind, and Docker names their image only by its `sha256:` digest because the tag has moved on. OmniGrid looked that up on Docker Hub as if it were a repository, got nothing back, and marked every one ERROR — three red rows for one `portainer_agent` update, plus a pointless Hub request each on every refresh. They now show **UNKNOWN** (there is nothing to compare against), make no registry request and get no Hub link; a real lookup failure on a normal image still shows ERROR. Separately, the Image column in the Stacks and Services tables now clips at its column width with an ellipsis and shows the full image on hover, so a long digest or private-registry path can no longer paint over the Health pill beside it.
- **A stack update that never finished rolling out was reported as a success.** When the new containers hadn't started by the end of the wait, the update logged a warning and was recorded as ✅ updated — no failure alert, so the first sign of trouble was the app itself going quiet. It now fails, names the service that was still updating, and sends the usual failure notification. When Swarm **can't place** the new container at all, the update no longer waits out the full 5 minutes: within about 30 seconds it fails with Swarm's own reason and what to change — for a service allowed one replica per node that updates *start-first*, that the new container can never start beside the old one, so the stack needs `order: stop-first`. And the message now says whether the old replicas are still serving (usually they are) instead of warning that the service "may be down".
- **Recreating or retagging a container could remove it when the new image failed to download.** Docker reports a failed download with a normal success status and puts the error at the very end of its progress output; OmniGrid only checked the status, so it carried on, stopped and removed the old container, and then couldn't create the new one — leaving no container at all when switching to a new tag. A failed download now stops the operation before anything is touched.
- **"Resume all paused hosts" in the web assistant now actually resumes them.** The assistant replied "Resuming sampling for all paused hosts" and showed **✓ Ran: Resume hosts**, yet every host stayed paused. The action only worked on hosts ticked in the Hosts view, so with nothing ticked it quietly did nothing. With no selection it now resumes every paused host, whether the whole host or just some of its providers were paused, and the toast shows how many were resumed. Ticked hosts still limit it to those.
- **"Why did it fail?" no longer offers a rollback for a failure a rollback can't fix, and no longer calls every exit 137 an out-of-memory kill.** A Tautulli task that exited 137 was captioned "Killed — out of memory" above a red **Roll back to previous version** button — on a service whose running and remote images were identical, so there had been no update to roll back to, and for a cause the classifier itself declares unfixable by any action. Three things were wrong and all three are fixed: a cause named from the exit code now obeys the same action rules as one named from the log (only a genuinely unrecognised failure still offers rollback as a last resort); exit 137 is now reported as **"Killed by a signal"**, because 137 only means the process was killed — by the out-of-memory killer, yes, but equally by a stop that outran its grace period, a failing healthcheck, a drained node, or a person — and the hint now lists those and gives the command that settles which; and the log lines shown beneath a verdict are captioned honestly. Previously a harmless "Disabled HTTPS because of missing certificate and key" warning was printed as the evidence for an out-of-memory kill, picked only because it contains the word "missing". When nothing in the log actually matched, those lines are now labelled as the last error-shaped output rather than as the reason. A log that genuinely says "out of memory" is still named as such, with the higher confidence that comes from having read it.
- **A multi-arch image no longer shows "update available" when the architecture you actually run hasn't changed.** `caddy:2-alpine` was reporting an update on an amd64 Swarm while simultaneously showing healthy and the same running version — because Caddy had republished only the ARM builds. A multi-arch tag has one top-level digest covering every architecture, so it moves whenever *any* of them is rebuilt, including ones your fleet never pulls. When the top-level digests disagree, OmniGrid now resolves both down to the image for the architecture each placement actually runs on and compares those; only a real difference is reported as an update. A service spread across architectures counts as current only when every architecture it runs on is current, and anything that can't be proven identical still reports an update — a missed update is worse than a spurious one. The extra lookups happen only on rows that would otherwise claim an update, so a fleet that is up to date costs nothing extra. `/api/items` marks these rows with `digest_differs_other_arch` so the reason is visible.
- **UnifiedSSO's brand icon never rendered, despite shipping with one.** The artwork was in the icon set but the resolver was never told about it, so every row fell through the "does this slug exist?" gate and drew a blank slot. The stack and all three of its services (`unifiedsso_web`, `unifiedsso_caddy`, `unifiedsso_auth-service`) now show the mark, as does a host whose icon is set to `unifiedsso` / `unified-sso` / `unified_sso`, or an item simply labelled "Unified SSO". The artwork was also refreshed from the app's own current icon (blue, was indigo). The wiring is now covered by tests, including two standing checks that catch the same class elsewhere: every registered icon slug has a file on disk, and every brand with a dark-theme variant actually ships the `-dark` file (a 404 that only appears on dark theme, so nobody working on light would see it).
- **Asking the assistant to find something and then act on it did the finding and skipped the acting.** "Find the MAC address on this switch and bounce its port" ran the lookup, reported the port, and stopped — no bounce, no confirmation prompt, no error. Asking for the same bounce *without* a lookup worked perfectly, which is what made it look intermittent rather than broken. The cause was that a reply arriving after a diagnostic step is assembled by different code from a reply that needs no diagnostic step, and only the second knew what to do with an instruction. So the instruction was read, understood and thrown away — a request whose whole point was the second half could never perform it. Both paths now behave the same: the instruction is carried out, and if it is something destructive you are asked to confirm it exactly as you would be had you asked for it directly. This also explains the "(empty response)" replies reported alongside it — when the entire reply was the discarded instruction, there was nothing left to show either.
- **A tenth of everything written to the log was the same DNS failure, repeated for hosts already known to be unreachable.** The port scanner looked each target up once, then handed the *hostname* to all 283 per-port probes, so every port repeated the same failing lookup. Each probe gave up after two seconds while the container's resolver was still working through its search domains, and the abandoned lookup surfaced later as an unretrieved error — arriving in bursts as wide as the scan runs ports in parallel. That was 7,809 lines in one day, for hosts the startup check had already reported as unresolvable, plus around seventeen seconds of scanning per host to prove it 283 more times. A name that does not resolve is now not scanned at all: one line saying so, and the same "does not resolve" result the caller already read. Nothing is invented in place of the scan — the port list comes back empty rather than as 283 ports reported shut, because a lookup that never reached a packet did not observe anything.
- **The assistant replied "(empty response)" instead of saying what it was about to do.** When a reply is nothing but an instruction to run something, the instruction is stripped out before the text is shown — so a model that answered with the instruction alone, and no sentence around it, left nothing to display. The request had succeeded and the action had been recognised; only the chat looked blank. It now says what it is about to do, using the action's own name. **Follow-up patch:** that was true of a reply given straight away, but not of one given after a diagnostic step — there the instruction was being discarded as well as hidden, so nothing ran either. See the separate entry above; both paths now say what they are doing AND do it. A destructive one reads as *proposed* rather than as done, because it has not run at that point and still waits on the confirmation beneath it.
- **Gemini's fast models started thinking again after a version bump.** Flash models are meant to skip the internal "thinking" phase so the palette answers quickly, but the rule that switched it off tested for the literal text `2.5` in the model name — so moving to `gemini-3.8-flash` silently opted out, and every call has been thinking since. The test now reads the version as a number, so a new version line keeps whatever behaviour its family already had. Pro models are untouched (they only operate in thinking mode and reject the setting), and a model whose version cannot be read is left alone rather than guessed at.
- **Newer OpenAI models refused every request, and the only visible sign was the Test button.** OpenAI stopped accepting `max_tokens` on its recent models and wants `max_completion_tokens` instead, so a ChatGPT provider set to one of them answered `Unsupported parameter` to the connection test — and would have answered the same to every actual question, since both paths sent the same thing. The obvious fix is the wrong one: DeepSeek shares this code, and the Base URL field exists so you can point a provider at a self-hosted server, and those accept only the old name. Matching on the model id is no better, because the names that changed share no pattern with the ones that did not, so it would need editing again for every future model and would misjudge a self-hosted one in the meantime. So OmniGrid asks instead of guessing: it sends the widely-accepted form, and if an endpoint refuses and names its replacement, it sends it the other way and remembers that endpoint's answer. One extra call the first time a provider is used, never one per question, and a self-hosted server is never handed a parameter it would reject. **Follow-up patch:** fixing that surfaced the next problem behind it — the parameter was accepted and the model then answered "Could not finish the message because max_tokens or model output limit was reached". These models reason before they write, and the connection test deliberately asks for a single token, so the model spent that one token thinking and produced nothing. Raising the test's budget would have been the wrong answer: it would burn real reasoning tokens on every click to learn nothing, because getting that far already proves the credential and the model id are right — a bad key still answers 401 and a wrong model still answers 404. The test now passes in that case and says why, rather than reporting a failure that isn't one. On real questions the same thing is a genuine failure, and it used to arrive as an empty reply you could not tell apart from the model having nothing to say; it now names the cause and points at the Max response tokens setting. That setting's help text also covers this now — it warned about Gemini's thinking mode but not about OpenAI's reasoning models, which hit the identical wall — and notes that the Test button is deliberately exempt from it.
- **The AI dashboard looked like it had ignored a model change.** After switching a provider's model, the summary line correctly showed the new one while the only row beneath it showed the old — which reads as a contradiction, though both were right: the row is a record of what the calls in that window actually ran on, and no call had used the new model yet. The rows now say which is which, so a model that is no longer configured is marked `previously used` rather than sitting there unlabelled next to a heading that disagrees with it. The explanation had existed only in a tooltip on the heading, which is not where anyone looks when two numbers appear to conflict.
- **Roughly a third of the log was two lines repeating themselves.** Reading the running system's own logs: one line per SNMP probe per host was 16% of everything written, and for network gear it said the same thing every time — a switch has no CPU or memory or disk to report, so it printed three blanks on every probe it will ever answer. Two internal "an update was dispatched" notices were another 15%, duplicating notices the samplers already write with the actual measured value beside them. The SNMP line now appears when a host is first seen and whenever what it reports *changes* — a switch that stops listing its interfaces, a server that stops reporting memory — which is the thing worth noticing rather than the reading itself. The two dispatch notices are silenced, joining others suppressed for the same reason; the updates themselves still reach the page exactly as before, only the log line is dropped. Combined with the naming fix in the previous release, the log should be around half its former size, and what remains is more likely to be worth reading.
- **When the assistant failed to find a MAC address, the explanation ran off the side of the sidebar.** The little note under a reply comes in two forms — one for something a tool worked out, one for something it couldn't — and only the first had been told it was allowed to wrap. The second is the longer of the two, because it quotes the switch's own words back at you, so it was the one that spilled out of the panel and got cut off mid-sentence. Both now wrap, and both can break a long address or hostname rather than pushing the box wider than the panel.
- **The Apps page was reading a week of history to draw two hours of it.** The little uptime sparkline on each app tile shows the last two dozen checks — about two hours' worth — but the query behind it read everything kept, seven days by default, and sorted the lot before throwing almost all of it away. It was the slowest query on the system. It now reads a window sized to what the chart can actually display, with a wide margin for gaps: on a test set of nearly a million rows, 521ms became 115ms for byte-identical results. The margin is calculated rather than fixed, so raising the check interval widens the window instead of quietly cutting charts short. One deliberate consequence: a service that has not been *checked at all* for longer than that window now draws an empty sparkline rather than a week-old one — the tile still tells you when it was last checked, right beside the chart. A service that is checked and *failing* is unaffected and keeps its full line, since a failed check is still a recorded result.
- **The UPS input-voltage graph was showing you a straight line regardless of what the voltage did.** It was drawn from zero upward, and mains never goes near zero — so a supply moving between 200 V and 231 V was squashed into the top eighth of the box and came out flat. Simply starting the graph at the lowest reading instead would have swapped one wrong picture for another: a rock-steady supply drifting three volts would then have filled the whole box and looked alarming. The graph now sizes itself to the readings when they actually move, and holds a fixed twenty-volt window when they don't, so a real sag stands out and ordinary wander still looks like ordinary wander. Battery, load and runtime graphs deliberately still start at zero — for those, zero is the thing you are watching for, and a line sitting well above it is the reassurance.
- **Three graphs stated a number without saying what it measured.** The UPS runtime graph was labelled `77` and `0` while its own caption alongside read `low 57m`; the two Prowlarr graphs gave a bare scale where the text around them was talking about milliseconds and percentages. All three now carry their unit. (Graphs that count things — streams, devices, waiting items — keep a plain number, which is correct for a count.)
- **A diagnostic that was a fifth of the log, and could not tell you which host it was about, now names its host and speaks only when something changes.** Reading the running deployment's own logs turned up `[beszel] efs-aggregate ?:` — 360 occurrences in an eleven-minute sample, 18% of everything logged, and every single one said `?` where the hostname belonged. The host key is not present at the point that line is built, so it never could say. A line a few above it had already been deleted for this exact pair of reasons, and the comment recording that deletion sat directly over a line that had inherited both. The host is now passed in, and the line reports on first sight of a host and whenever its totals actually move — which is when a disagreement with the disk chip would be worth noticing — rather than once a tick forever.
- **Per-chip port results open faster, and one of the queries behind them was showing up in the slow-query log.** The fleet-wide "newest sample per group" reads were rewritten some time ago to let the database seek an index instead of sorting everything it touched; the three single-host versions were missed. One of them turned up as the slowest query in a sample taken from the running system, on a path the interface uses to draw a chip's per-port detail — though those warnings come and go with load, so the rewrite rests on the query shape rather than on that one reading. All three now use the same form as their fleet-wide siblings, with the two results proved identical row-for-row, including where the newest row's columns are empty and where timestamps tie. The Apps sparkline rollup also gains an index matched to what it filters on, so it stops reading every per-port row only to discard it — its remaining cost was a different problem, since fixed — see the Apps sparkline entry above.

- **Asking the assistant to find and bounce a port now shows you what it found and what it did.** Three things were missing and all three are fixed. The switch port it resolved was already being sent to the browser but never displayed, so it appeared only if the reply happened to mention it — it is now stated plainly under the answer as "&lt;MAC&gt; is on &lt;port&gt; of &lt;switch&gt;". The bounce reported itself finished the moment it was dispatched, which is wrong: the port is deliberately held down for about thirty seconds first, so the chat said "Ran" while the port was still down and never spoke again. It now says "Bouncing &lt;port&gt; — down 30s, waiting for it to come back", follows the operation, and then says the port is back, or that it failed and why. And when the assistant announces a lookup but doesn't actually start one — which it still does occasionally — the reply no longer just ends in silence: it says so and offers to ask again. **Follow-up patch:** none of that helped when the lookup itself failed, which turned out to be what was actually happening — the assistant asked the switch, the switch did not answer with a port, and every path that could have said so was closed at once. The chip under the answer was only ever drawn on success, and the "didn't start it" notice stood down whenever a lookup had run, on the reasoning that running one counted as acting. It does not: fetching something is not acting on what came back. A failed lookup now says so under the reply, in the switch's own words — "Couldn't find &lt;MAC&gt; on &lt;switch&gt;: …" — and the same applies to every other thing the assistant can go and fetch, so a failed fetch can no longer reach you looking like an answer. The lookup also kept no record of why it failed; it now writes one either way, so the next failure is readable in Admin → Logs instead of having to be reconstructed. **Follow-up patch:** the assistant now gets one corrective re-ask when it narrates instead of acting — it is shown its own reply back with the results still in hand and asked to finish or explain, once, never in a loop. Running the matcher that decides this over the replies the switch work actually produced caught it firing on "The port is gi3. Let me know if you want me to bounce it." — a reply that had already answered and was politely handing the next step back. That is the most ordinary way to close such an answer, so a large share of perfectly good turns would have been re-asked and paid for twice. "Let me know" is now read as the hand-back it is rather than an announcement, on both sides of the wire.
- **"Find the port holding this MAC and bounce it" now finds the port.** It had been reporting the address as absent from a switch it was plainly on. The switch — an SG300 — answers `show mac address-table` one screen at a time and then waits for a keypress, so what came back was the banner, the command, and the table's heading, with the row underneath it never sent. Every reply stopped in the same place, one character into the word "Port". Paging is now turned off before the query, and the commands are sent one per line rather than joined with semicolons, which a switch reads as a single command it doesn't recognise — that had no effect while only one command was ever sent, and would have broken the moment a second was added. Nothing next to this caught it: the bounce commands sharing the same connection print no output at all, so they never meet the pager. **Follow-up patch:** the command was also being typed while the switch was still printing its login banner, arriving spliced onto the end of it. This switch echoes and buffers, so it accepted the command every time; one that ignores input while printing would have dropped it, and the result would have looked like a device that answered nothing rather than one that was never asked. The banner is now read and set aside before anything is typed, and a device that stays quiet is not waited on. A side effect worth naming: whether the command "worked" is now judged on its own reply instead of on the connection having printed a welcome, which previously counted as an answer on its own.
- **OmniGrid no longer reports an update to the build it just deployed.** For about ten minutes after deploying itself it showed an update as available, against the image it had that moment finished rolling out. Two things had to line up. The values shown after a restart come from a snapshot the previous container wrote, which exists so the page paints immediately instead of waiting on a fresh reading — but it carried the previous container's timestamp with it, so the new one counted its predecessor's reading as its own and saw no reason to take another. And the record of what each image's latest version is, which is kept so a restart doesn't have to re-check every image, was reloaded including the entry for OmniGrid's own moving tag — the one tag that had certainly just changed, since changing it is what caused the restart. The snapshot is now treated as what it is, last-known values rather than a current reading, so a fresh one is taken straight away; and tags that get republished in place are re-checked after a restart instead of being assumed. Pinned versions are still remembered, so a restart is no slower for everything else.
- **A tool call the assistant ran and lost is now recorded as failed, not as a success.** Every lookup the assistant performs writes a row to History. The row's wording already said what happened — "… → error" — but the status beside it was filed as a success regardless, because the outcome was worked out and then only used to build that sentence. Filtering History for failures therefore hid the exact calls worth finding, and the count of failed lookups read as zero however many there had been. The status is now the real one, and the row carries the reason as well.
- **Every host showed an error after the last deploy; fixed.** Clearing out a spent diagnostic dump in the Proxmox Pulse reader left behind the loop that read one of the values it had removed, so the reader raised on every run. Nothing was actually wrong with Pulse or with any host — but the per-host endpoint had no protection against its own reader failing, so one broken line returned an error for the whole page rather than for one provider. Both halves are fixed: the leftover loop is gone, and the Pulse reader now honours the promise its callers were already relying on — if it ever fails again it reports Pulse as down, with the reason in Admin → Logs, and every other provider and host keeps rendering. Storage totals on pooled hosts had not corrected either, because the endpoint that recalculates them was the one erroring; they update on the next refresh.
- **A busy AI provider is now retried instead of surfacing as a failure.** When the provider answers "currently experiencing high demand", that is it declining to start rather than struggling to finish -- but the retry rule treated a slow reply as a reason not to try again, and declined. The fallback provider could not step in either, because the size limit for handing a prompt to a backup provider was fixed at a value the AI sidebar's prompt has always exceeded, so a configured fallback could never engage there at all. Refusals are now retried, and that size limit is a setting in Admin -> Config with a default high enough to be a guard rather than an off switch.
- **Routine host-sampling traces no longer appear as errors in the log.** One provider's per-host diagnostic listed field names, one of which contains the word "error", and the log classifier read that as the line reporting one. Around twenty hosts every few minutes were filling the error view with something that was working as intended.
- **A NAS no longer reports several times the storage it has.** A TrueNAS host showed 24.5 TiB against a real 6.5 TiB. Pooled filesystems like ZFS quote the whole pool's free space inside every dataset's size, so adding the sizes up counts that one number once per dataset -- this host had eighteen datasets on one pool, each repeating the same 1061 GiB. Each pool's free space is now counted once and only the datasets' own usage is added. Hosts without pooled storage are unaffected: their totals come out exactly as before. The per-mount list still shows each dataset's own figures. The same roll-up on the Beszel side, used when an agent is configured with a list of extra filesystems, is corrected the same way. The same correction applies to a step that ran afterwards and re-added the per-mount sizes to cross-check them: on a pooled host that sum is always inflated, so it was replacing a correct figure with a wrong one — a firewall running ZFS reported 8.6 TiB of storage against a real 0.86 TiB. Hosts without pooled storage are unaffected; verified against every mount on the live fleet.
- **When an AI request fails, the sidebar now says why.** It showed a bare "Failed" whenever the response was not JSON -- which is exactly what a reverse-proxy timeout or gateway error looks like, since those answer with an HTML page no matter what was asked for. The reason was read, found unparseable, and thrown away. Both AI paths now run the response through the same formatter the rest of the admin screens use, so a gateway timeout reads as a gateway timeout.
- **The AI no longer says it will look something up and then stop.** Asked to find a device by MAC address on a switch and bounce its port, it would reply that it was going to check which port -- and nothing further ever arrived. It was following its own instructions: everything telling it when to go and fetch data described a troubleshooting question, and this was an action, so it never actually asked the switch. It is now told that an action whose target has to be looked up first needs the same lookup, and that announcing a lookup it has not started is the worst answer it can give.
- **The two-factor QR code on the login page now renders as a QR code.** When an account is required to set up two-factor authentication, the enrolment step shown at sign-in was falling back to printing the raw setup link as text instead of a scannable code, because it pointed at a file the QR library does not publish. The same step reached from Profile -> Security was always correct. A new check now refuses to ship a page that points at a vendored file which is not there.
- **Two front-end defects surfaced by the newer linter.** A duplicated field in the AI sidebar's saved-conversation shape, and an unused argument on one live-updates handler.
- **A NAS now shows the disk space across its pools, not just its system dataset.** Where several sources report a machine's disk, the one that measures the whole machine now wins over one that only sees a single filesystem, regardless of which reports last. Previously a TrueNAS host showed 394 GB (its root dataset) while the pools it actually stores data on — 13.4 TB — had already been reported and were being overwritten. Nothing to configure; hosts with only one source are unaffected.
- **A Docker node added directly (not through Portainer) now shows the same CPU, memory and disk as the Hosts page.** Its card showed only a core count and Docker's own disk usage. Two causes: those cards are built at the very end of a refresh, after everything that gathers host figures has already run, so nothing filled them in; and the lookup that matches a node to its configured host was case-sensitive, so a machine calling itself `TrueNAS` never matched the host set up as `truenas`. The cards are now filled from the last successful reading for that machine, and the match ignores case like every other one does. Separately, the Nodes and Hosts views had also drifted apart in how they resolve which address to monitor — only the Hosts view understood the host's Address field — and they now share one resolver.
- **"Fix permissions" now tells you when TrueNAS won't allow it.** TrueNAS protects its builtin groups from membership changes, so the automatic fix cannot work there — it now says so and points at the alternative (use a root SSH user for that node, which changes nothing on the machine). It also no longer claims the change was applied when it was refused, and it shows a progress message while it works.
- **"Fix permissions" failed on TrueNAS, and looked like it was doing nothing.** It was sending the wrong kind of group id, which TrueNAS rejected. It now also shows progress while it works — it opens a connection, makes the change and reconnects to check, which takes a few seconds.
- **A button showed its own internal name instead of its label.** The new Fix-permissions button read `nodes.fix_socket_btn`. The translation was there — the code asked for it in a way that could never fall back correctly. Fixed, and a new check now refuses to let any screen text ship without its translation: it verifies all 4,582 of them on every commit.
- **"Fix permissions" failed with "Unknown Docker node".** It was sending the node's display name where its internal id was expected, so the server could not find it.
- **A Cisco switch would say it was rebooting and then cancel itself.** When the switch had unsaved changes it asked *two* questions before reloading, and OmniGrid only really answered the first — the leftover keystroke landed on the second question as "no", so the switch called the whole thing off and you got "device did not reboot within 15s". Each question is now answered as it appears.
- **Rebooting a host from the web assistant could come back as an HTTP 502.** The request used to stay open for the whole conversation with the device — up to about 25 seconds for a switch — which is long enough for a reverse proxy to give up on it even though the reboot was fine. It now runs in the background like a port bounce does: you get an immediate confirmation, the device’s own output appears in the running-operations panel and the history row, and a notification tells you how it went.
- **"Mark all read" in notifications gave no sign it was working.** The badge, the rows and the button itself all stayed exactly as they were until the server replied, so the click looked like it had done nothing and people clicked again — each time sending another request. Everything now marks itself read the moment you click, the button shows a spinner and won't fire twice, and if the request fails it puts the unread marks back.
- **"Stacks 1" with no Update button anywhere.** The badge counts every item running a stale image, but two kinds of item had no button to go with it: a direct-Docker compose stack that you'd expanded (its services update with the whole project, so they have no button of their own — and the stack's own Update button was hiding because the stack was open), and a service deployed outside any stack OmniGrid can update. The first now keeps its Update button while expanded. The second — and anything else counted but not clickable — now says why on the row, with a tip on what to do instead.
- **The status and health filter chips on Stacks / Services actually filter again.** Clicking **Offline**, **Degraded**, **Updates**, **Up-to-date**, **Errors**, **Unknown** or **Ignored** highlighted the chip (and the counts on the chips were always correct) but the table below kept showing every row — only a search, a sort, or a page reload appeared to apply it. An internal caching optimisation on the filtered-row list meant the table stopped being notified when the filter changed. The cache is gone; the chips now narrow the table immediately, and **All** restores it. Two related fixes came out of the same area: the **Updates** chip and its filter now agree (the chip counts only updates you can actually act on — a stopped/orphaned container with a stale image was excluded from the count but still appeared when you clicked it), and the header **select-all** checkbox no longer mis-reads as "all selected" when you have the same *number* of rows selected from a different filter (which also made select-all clear the selection instead of selecting).
- **Bulk actions no longer act on rows hidden by the current filter.** Selecting rows and then filtering used to leave the bulk bar offering, say, "Remove (5)" while the table showed three unrelated rows — and running it would have hit all five, including the ones you could no longer see. Update / Restart / Remove now apply only to the selected rows that are **currently visible**, and the bar shows "N hidden by filter" when the filter is hiding part of your selection. Your selection itself is never discarded — clear the filter and it's all still there.
- **The web AI assistant can now reboot a host by name** (e.g. "reboot ubuntu") from the command palette and the AI sidebar — matching the Telegram assistant, which already worked. Previously the web assistant correctly understood the request and named the target, but the host it named was never passed to the reboot action, so it aborted with "No host selected" unless that exact host's drawer happened to be open. The AI-named host now flows through every dispatch path (sidebar approve-then-confirm, sidebar autonomous, and the Cmd-K palette). The destructive-action confirmation is unchanged — you still confirm before anything reboots. This also works for a host that isn't currently on screen or is named by an alias/label (e.g. "reboot dns01" when its telemetry is stale) — the target is resolved against your full host list, not just the hosts currently visible to the assistant. Typing the host name directly into the Cmd-K palette — `/reboot <host>` → **Reboot a host** — now targets that host too (previously it ignored the typed name and said "No host selected"); a name that matches nothing gives a clear "No host matches …" message. And when the assistant confirms a reboot but only names the host in its written reply (some models skip the internal target directive), OmniGrid now recovers the target from your request / the assistant's reply instead of stalling on "No host selected".
- **Stacks / Services now reflect the real state promptly after a Refresh, a Cleanup, a write op, or an OmniGrid restart** — instead of showing old versions/status and only catching up a poll cycle (or ~30s) later. The items view serves the last snapshot instantly and rebuilds the cache in the background; that background rebuild now emits a completion signal so the view updates on its own within about a second of fresh data landing (the "Refreshing…" indicator clears when it arrives) rather than sitting stale until the next poll. After an OmniGrid restart the first rebuild is also faster: the resolved remote-image digests are now persisted and reloaded on boot, so the first gather reuses them instead of re-checking every image's registry from cold.
- **Direct-Docker nodes no longer show a false "all host-stats sources failed" error.** A node managed directly over SSH/TLS (not via Portainer, and with no Beszel/node-exporter/SNMP/etc. provider mapped to it) was flagged with a red "N SOURCES ✗ — all configured host-stats sources failed" badge, because the check assumed every node should report host stats once any provider is enabled fleet-wide. Those nodes run on Docker-derived signals by design, so they now show a neutral **"Docker"** chip (hover explains it) instead of the red error. A curated host whose providers genuinely failed still shows the red ✗.
- **Updating Portainer itself no longer shows a scary false failure.** Because OmniGrid manages containers *through* the Portainer API, recreating the **Portainer** container restarts that API mid-operation — your reverse proxy returns a `502 Bad Gateway` and the update used to report `inspect HTTP 502: … Container update failed` even though Portainer had (almost certainly) updated and come back. OmniGrid now recognises a Portainer self-update: the dropped connection is reported as **success** with a clear "Portainer is restarting to apply its update — refresh in ~30s to confirm it's back on the new version" message, instead of the red error. (To update Portainer with no blip at all, manage its host as a **direct-Docker node** — that path recreates over SSH and doesn't depend on Portainer staying up.) Updating any other container is unchanged, and a *genuine* Portainer error still falls through to the normal recovery path.
- **SSH to legacy network devices now works** (old Cisco / managed switches, PDUs, IPMI / iDRAC / iLO BMCs, ESXi shells, some NAS firmwares). These devices often speak only the older SSH crypto that modern OpenSSH disabled years ago, so an SSH **Run command** or **Telegram restart** failed before authentication with a bare *"No matching key exchange algorithm found"*. OmniGrid now appends those legacy algorithms (SHA-1 key exchanges, CBC ciphers, SHA-1 / MD5 MACs, and DSA host keys) to the SSH negotiation **as a fallback only** — a modern Linux host still negotiates modern, strong algorithms unchanged, and the legacy set is used solely when the device offers nothing better. A device too old even for that fallback now gets a clear, actionable error instead of the raw library dump.
- **Nginx Proxy Manager** — the "days until expiry" on certificates is no longer off by one at the day boundary. A certificate valid until the end of today now reads "expires today" (0 days) instead of "expired 1 day ago"; every near-boundary count is correct.
- Asset inventory no longer shares the same icon as Services (both rendered a box/package glyph). Asset inventory now uses a distinct clipboard-list icon in the admin sidebar nav, the admin page header, and the stats dashboard card.
- Apps — per-row action buttons (e.g. Bazarr's **search subtitles for this title** lens, qBittorrent recheck / force-resume, GitSync per-pair sync) now show a **spinner and disable while the action runs** instead of looking inert until the toast lands seconds later. Dispatching the same action against two different rows in quick succession also no longer silently does nothing on the second click.
- Stats — the **Samples** icon no longer collides with the **Apps** icon (both rendered the same grid glyph). Samples now uses a distinct layers icon in the stats sub-tab nav, the dashboard, and the Samples page.
- First page-load after a new release no longer throws `Alpine Expression Error: app is not defined` and freezes on the loading skeleton until a manual refresh. The Alpine bootstrap gate waited up to 2s for the `app()` factory and then started Alpine regardless; when the `app.js` ES-module import graph transiently fails to finish on that very first cold load (one freshly-versioned module file momentarily unavailable mid-deploy), the factory was never defined and Alpine threw against it. The gate now performs a single automatic reload in that case — invisible auto-recovery instead of a manual refresh — guarded so a genuine persistent failure surfaces the error rather than looping.
- Stats dashboard — the Apps card now reports **app-level** health (e.g. "1 degraded") so it agrees with the Apps page instead of showing the instance/chip-level count (a single degraded app with 2 down chips previously read as "2 down" on the dashboard but "1 degraded" on the Apps page). The instance count moved to the card's sub-line.
- Admin → Apps — the per-app editor fields (API key / credentials / Test connection) now appear for an app instance even when the chip isn't linked to a catalog template, as long as its name identifies the app. Previously the editor matched the app by catalog slug only (while the card's expanded section matched by name too), so an app pinned/named without a catalog link showed its card extras but no editor fields.
- Apps — an app that needs credentials (e.g. RustDesk) no longer fires a failing background data request when it hasn't been configured yet. A wide app card shows its expanded section by default, which was kicking a fetch even with no username / password entered — surfacing a console error and a brief failure flash. The card now shows its "no credentials set — add them in Admin → Apps" hint straight away and only fetches once the credentials are saved.
- Telegram `/upcoming` — a release list with many entries produced a message over Telegram's 4096-character limit, which Telegram rejected and the bot silently dropped (no reply). The reply is now built under a safe length budget — it shows as many releases as fit, then a "…and N more — narrow the window or filter by type" hint — so the command always replies. Telegram send failures are now also logged with the API's own reason (e.g. "message is too long") so any future delivery problem is traceable.
- Custom-dashboard release-calendar widget — the refresh spinner now reliably shows when you step to the previous / next month (previously it could flash imperceptibly on an already-loaded month, looking like nothing happened). **Follow-up:** the spin flag now reassigns the whole refreshing-state object rather than mutating a nested key, so the pill spins dependably on every month change (a nested-key update wasn't always picked up by the reactive binding).
- Admin → Logs — informational app status lines that happen to include a count label like `failed=5` (e.g. Tdarr / Seerr "fetched …" summaries) are no longer mis-coloured as errors. The log classifier now trusts a line's own declared level (`[app] INFO …`) over stray keywords in the body.
- Performance — the schedule-queue / audit-history views ran an un-indexed `COUNT` over the full history table (a ~290 ms slow query on a large audit trail). Added a matching index so the count and the listing both seek directly.
- Custom-dashboard release-calendar widget — fixed a `_arrCalSpin is not defined` console error that could fire when stepping months in some load orders (the per-widget module's spinner helper hadn't bound yet when the tile mounted); the widget now guards the call and falls back gracefully until it's available.
- Settings & Stats labels — added the missing host-stats provider labels (qBittorrent, *arr, FlareSolverr, AdGuard Home, ddns-updater, Seerr, Kavita, Tdarr, Prowlarr, baseline, Speedtest Tracker, prayer times, Pi-hole, Fing, Gemini) and the per-table sample labels for the newer sampler tables, so the Settings → Host stats list and the Stats per-table breakdown show real names instead of the raw key.
- APC UPS card — the battery / output-load / runtime-remaining trend sparklines were rendering too small to read (clobbered down to a dense in-card size); they now draw at a comfortable readable height in the expanded card / drawer.
- Stats per-host breakdown — the drill-down popup header now leads with an icon, matching the rest of the dashboard.
- Stats dashboard — the loading skeleton now shows the same number of cards as the loaded view. The "Problem hosts" triage card previously had no skeleton and only appeared once loaded (when there were problem hosts), so the grid visibly grew by one card on load; it's now always present with its own skeleton, turning red and click-to-filter only when there's something to act on.

- **Tautulli card no longer crashes the dashboard.** The Tautulli app card's "plays by day" / "plays by hour" bar charts were drawn with a template loop nested inside the SVG, which the browser mishandles — it threw an uncaught error that could blank the rest of the page. The charts now render as a single SVG path (the same technique every other chart uses), so they draw correctly and can't take the UI down with them.
- **Plex / Tautulli / Seerr avatars now load.** A now-playing or requester avatar served from `plex.tv` redirects to wherever that avatar actually lives (a Plex CDN, gravatar, S3, …); the image proxy was refusing to follow that redirect and showed a broken image. It now follows the redirect to any genuinely public host while still blocking redirects to internal / LAN addresses.
- **Admin → Docker Nodes** — the per-node "Test connection" button now uses the same styled control as every other integration panel (it was a plain mismatched button), and a missing translation key on the Save button is fixed.

### Security

- **The Telegram bot follows OmniGrid's roles.** Any linked account could run commands that change things, even a read-only, disabled or deleted one. Those now need an active admin, and editing an old message no longer runs it again.
- **Images fetched from other sites can't run scripts.** An SVG served through OmniGrid's image proxies could carry a script that ran as you if it was opened as a page.
- **Guessing passwords and 2FA codes is limited again.** Wrong 2FA codes never led to a lockout, and a client that faked its address could keep guessing passwords. Attempts are now also counted per account.
- **Stored secrets stay on the server.** Configuration snapshots contained some passwords and keys, and read-only accounts could see the SNMP community and the login names used for hosts, groups, registries and apps. If you shared a snapshot or a host export made before this version, change the passwords in it.
- **The Webmin login stays out of the log.** Each sign-in to a Webmin server wrote its live session to Admin → Logs.
- **The WeatherAPI.com key stays private.** When the service couldn't be reached, the error on the page, in Telegram and in the log contained the key. If you use that service, consider replacing the key.
- **SNMP passwords aren't sent to the AI service.** The SNMP community was part of the settings that go along with every question from the web page. If you use the assistant with a private community name, consider changing it.
- **Changes to your own profile are protected against requests forged by other sites,** like every other change.
- **Every dependency refreshed; the five open advisories are gone.** They were all in the linting tools used while developing, never in anything the dashboard runs or serves to a browser, so nothing was exposed — but a quiet advisory list is what makes the next one visible.
- Cleared a static-analysis weak-hashing alert on the RustDesk integration. The pseudo device-id sent in the RustDesk login is now seeded from the app chip's URL field, read directly from the chip — never from the credential-bearing values the taint analyzer follows — so no credential reaches the hash. (Earlier attempts that dropped the username and then used the resolved base URL didn't satisfy the analyzer, because it treats every value returned alongside the password in one tuple as equally sensitive.) No credential has ever been hashed here, and RustDesk auth is unaffected (the id only needs to stay consistent within a login). The non-security SSH resolve-trace cache key (MD5) and the host-provider cache-bust key (SHA-256) are also marked `usedforsecurity=False` to reflect their intent. No behaviour change.
- The per-app image proxy (used to load app posters / thumbnails server-side) now re-validates every redirect hop instead of following redirects blindly. A redirect off an allowed image host to an arbitrary address — a LAN host or a cloud-metadata IP — is rejected rather than fetched and cached; same-host redirects (http→https) still work, and the legitimate cover-art redirect chain (coverartarchive → archive.org) is preserved via a per-app allowlist. App credentials are never sent to a cross-host redirect target.

### Internal

- **A deploy that can't sign in to the image registry says why.** The log and the failure message name the problem, such as a token that has to be renewed, and never show the token. A network fault is tried again first.
- **The project can be worked on from a Mac as well as from Windows.** The commit checks use the project's own Python environment on both, the check that refuses assistant lines in commit messages also runs on a Mac, and the style checker works on a fresh copy, where a file it needs was left out.
- **The page's own code is now tested by running it.** The tests build the real page, press every Save against a throwaway server and check that nothing is refused or dropped. The commit hook also adds its line-ending fixes to the commit again, and a check that couldn't run counts as failed.
- **The old review-ideas backlog is gone.** `notes/note_review_ideas.txt` held ideas from earlier review rounds that are no longer wanted, so it was deleted (it remains in git history). The code and performance reviewer agents no longer expect it; the UX reviewer starts a fresh file with new ideas only.
- **The deploy and dependency-audit pipelines no longer contain any server address.** Addresses now come from CI variables: one for links people click (used in notifications) and one for the runner's own traffic. A run with a missing variable or secret stops at its first step and names what is missing, only one deploy runs at a time, and a failure notification now says whether anything was built. The weekly dependency audit also checks the repository out the same way the deploy does. **Create the new variables before taking this change, or the deploy stops at that first step** (the list is at the top of the deploy workflow).
- **A deploy can no longer send the version backwards.** After one release the live version read 1.6.1 instead of 1.6.56, because the pipeline asked the app for its version once, with a three-second limit, and fell back to a hand-kept `VERSION.txt` when the app was slow to answer. It now retries that read, and also reads the version off the running service's own image tag, which needs no request to the app. If a service is running and none of those can say what version it was on, the deploy stops with a message rather than guessing. `VERSION.txt` was raised to 1.6.55 so the next deploy continues at 1.6.56.
- **Python and npm dependencies were refreshed to current compatible releases**, including the committed npm lockfile and served vendor tree. This repository has no Composer package set.
- **OpenCode now has the same `/release` workflow as Claude**, with compact repository guidance in `AGENTS.md` and native Windows `python`/`npm` instructions.
- **The agent rule catalogue moved out of `CLAUDE.md` into `.claude/conventions/*.md`, one file per area.** `CLAUDE.md` is re-read in full at the start of every agent session, and at ~290 accumulated conventions the catalogue had grown to roughly a sixth of the context window — spent before any work began, most of it on rules irrelevant to the task at hand. All 294 rules are unchanged and verbatim in their topic file (backend core / backend data / hosts & providers / apps / AI & Telegram / ops & notifications / CSS / accessibility / i18n / Alpine / docs & deploy); `CLAUDE.md` keeps the architecture facts plus a one-line index carrying each rule's invariant and the file to open for the rest. `CLAUDE.md` went from 626 KB to 164 KB. Nothing ships differently — `.claude/` is excluded from the image build context.
- **A partial that names itself in an include marker is now refused before it can quietly delete page content.** Adding the shared chart-axis component introduced exactly this: its header comment documented its own call site, and the include expander is a plain search over the whole file with no idea what a comment is — so the example counted as a real edge and the partial included itself. The expander looped to its depth limit, and its response to markers it could not resolve is to strip them, so markup silently vanished from the assembled page while it grew by tens of kilobytes of duplicated content on the way there. The only outward sign was one line in the log. A lint rule now rejects a partial carrying a marker that names itself, and a test walks the whole include graph for cycles of any length.

- **Four notes that had quietly stopped being true, corrected where they were written.** All four were read as current within a single session and three of them produced a wrong conclusion before being checked: the engineering notes claimed an image-digest cache did not exist when it had shipped, claimed neither of two "still refreshing" flags reached the browser when both did, and the review backlog claimed the commit hook skipped the project-wide audits when it has run all ten of them, failing on warnings, since a second stage was added. The saved working notes still instructed future work to maintain the retired task list; those lines are gone, and the ones carrying advice worth keeping now point at this changelog. A record that reads as current is more dangerous than a missing one — it gets quoted.

- **New `/release` command, and a release is now one commit.** The release runs as ten named steps -- walk every changed file, sync the changelog and the docs that drift silently, then the gates cheapest-first, then one commit and a push that is confirmed to have moved the branch. It carries the traps this project has actually hit: a scoped lint is a DIFFERENT gate rather than a smaller one, since ten project-wide audits run only in full mode; and pushing is deploying here, so there is no later point of no return. Splitting a release across several commits is now explicitly against the agreement -- it produces a separate build and deploy for each piece of one change. **Follow-up patch:** each step now reports as `STEP n of 10` rather than a bare `STEP n`, so the progress line says how much is left instead of only where it is. The denominator is fixed at ten whatever happens -- a step that does not apply still counts, and a step that has to be retried is still that same step -- because a total that shrinks to flatter the remaining work is worse than no total at all.
- **`/pending` no longer reports two settled items.** The release-cycle document's steps that prune the retired task ledger, and the replacement tracking mechanism that is deliberately not being designed yet. A row nobody can act on, restated every run, is what stops a pending list being read.
- **Cut the log down to what is worth reading.** A sample of live steady state was 1,632 lines in eleven minutes, and two spent debugging aids accounted for a fifth of it: one announced its own existence on every host probe to prove a long-shipped fix had deployed (while printing `?` instead of the hostname, so it could not say which host it meant), and another dumped a raw JSON record every tick to work out which fields a monitoring version carries. Both questions were settled long ago. Also fixed a notification-delivery line that was filed as an error because it reports the severity of the notification it just delivered successfully, and a failure message that printed the word "error" followed by nothing at all when the underlying exception carried no text.
- **Stopped treating monitoring alerts as if they were virtual machines.** Pulse returns alert records inside the same arrays as guests, and they were being collected as though they were hosts. They are now recognised and skipped by kind. The check that decides what looks like a guest is deliberately left permissive -- tightening it previously excluded Docker containers and paused monitoring across the fleet -- so this only excludes record types that are explicitly not guests, and a test pins that it can never catch a container.
- **The commit-message hook that blocks AI attribution had a hole, and now has a test behind it.** The hook refused two of the three trailers in every environment, but the third -- the one prefixed with an emoji -- slipped through under a UTF-8 locale, which is exactly what git uses when it runs hooks. It now matches bytes rather than locale-decoded characters, so the result is the same everywhere. The new test found this on its first run inside a real commit; it also pins the carve-outs that stop the hook being routed around -- a genuine human co-author passes, and so does any message that merely mentions the CLAUDE.md file.
- **The task ledger is gone.** It had grown until every entry was a paragraph nobody read, costing more to maintain than it returned — first retired, then deleted outright along with every rule, agent instruction and pointer that referenced it, so nothing is left telling a future reader to update a file that no longer exists. This CHANGELOG is now the durable record of what shipped; anything code-complete but unverified is said when the work is handed over rather than filed. A replacement way of tracking releases is planned.
- **New `/pending` command.** Produces one numbered table of everything still open plus a single recommended next step, derived fresh on every run from uncommitted work, the unreleased CHANGELOG block, and the review notes -- never from memory. It is explicitly barred from suggesting a commit, a push or a deploy.
- **Type-checking tightened where it can be trusted**, which immediately surfaced two latent crashes, one of them already deployed. (An earlier attempt in this same unreleased block to keep the working agreement as a document in the repo has been removed — enforcement lives in the lint rules and the git hooks, which are checkable, rather than in prose that has to be read.)
- **Commits are now checked before they land.** A commit hook refuses any AI attribution in the commit message, and a matching audit sweeps the whole history for the same patterns (currently clean across 1,526 commits, including author and committer names). The pre-commit hook also grew teeth: it previously ran only the per-file checks on staged files, so the project-wide audits never ran on a commit at all. It now runs those and the test suite too, and any warning — not just an error — stops the commit. Test coverage was added for the switch reboot prompts and the Docker socket diagnosis, and `pytest` is now a listed dev dependency, without which the existing tests could not run.
- **AI actions now have a single registry (`logic/ai_actions.py`).** Every AI-invocable action and its aliases used to be declared in four separate places that nothing kept aligned — and the drift was real: **48 of the 86 entries in the browser's alias map could never fire**, because the reply is filtered against the backend whitelist before the browser ever sees it, so an alias registered only in the frontend was dead on arrival. Actions, aliases, destructive flags and host-targeting are now declared once and derived everywhere, so registering an alias is a single edit that works end-to-end (and those 48 dead aliases now work). A new `audit-ai-actions` lint rule fails the build on drift — including the dangerous case where an action's destructive flag disagrees with the UI and the confirmation step would be skipped.
- Dependency bumps: `fastapi >=0.139.0`, `uvicorn[standard] >=0.51.0`, and `webauthn >=3.0.0`. The webauthn major bump is additive/hardening only (PQC ML-DSA support, stricter CBOR validation, EdDSA encouragement); OmniGrid passes its COSE algorithms explicitly and its call/return surface is unchanged, so passkey registration + login are unaffected — and the lazy-import guard still degrades gracefully if the wheel is ever absent.
- App range pickers — the host-drawer charts time-range strip now uses the shared `og-range-picker` component (which gained an `aria-busy` / disabled-while-loading gate), removing the last hand-rolled range picker in the SPA and its now-dead CSS.
- Dev tooling — the in-repo linter now runs EVERY rule by default (nothing opt-in). A new `py-chained-comparison` check flags `a < b and b < c` (chain it as `a < b < c`), and the three large-backlog rules (broad-except, missing-docstring, sibling-label inputs) are now default-on with their existing findings grandfathered via a per-file/rule baseline (`scripts/.lint-baseline.json`) — so the full-tree report stays clean while any newly-introduced instance is caught immediately. Regenerate the baseline with `--update-baseline`; see the whole backlog with `--no-baseline`. (the missing-docstring backlog was then fully written out — 156 real one-line docstrings across ~55 files — and the broad-except backlog was then cleared too — 71 async sites that could swallow a task cancellation got a real CancelledError/KeyboardInterrupt carve-out, the rest got the sanctioned inline marker — so only the sibling-label (accessibility) backlog remains grandfathered).
- Dev tooling — added a default-on linter rule (`py-none-or-attr`) that catches the recurring IDE warning where a loop-mutable variable is dereferenced (`.attr` / `[...]`) across an `x is None or …` short-circuit — runtime-safe but the type checker can't narrow it, so it warns "Member None of `X | None` has no attribute". The rule is scoped to loop-assigned names guarded by an explicit `is None` (so safe string/list emptiness checks aren't flagged), and the existing instances were fixed by hoisting the compared value to its own local. Full-tree lint baseline stays at zero.
- Custom-dashboard widgets refactored into per-widget modules to match the per-app file model — each widget kind (clock, weather, moon, public IP, system stats, prayer times, release calendar) now lives in its own `static/js/widgets/<kind>.js` (render helpers + extender record) and `static/_partials/_components/widgets/<kind>.html` template partial, bundled by a widget registry that the generic helpers dispatch through (decoration icon, refresh support, freshness, availability) instead of a per-kind branch ladder. No user-facing behaviour change.
- Dev tooling — the in-repo linter's four weak-warning rules (enclosing-name shadowing, unused parameters, bare `str(.get())`, duplicate code blocks) are now first-class default-on checks in every mode, including the full-tree scan, after the entire pre-existing backlog was cleared to zero. Fresh instances of these are flagged on every per-edit, pre-commit, and full-tree run rather than only on touched files. The shadowing rule now correctly ignores `global` / `nonlocal` rebinds, and each rule gained a per-function `# noinspection` opt-out for the handful of sanctioned-pattern exceptions (contractually-fixed signatures, intentional shape-similar blocks, meaningful nested-helper name reuse). Also added sixteen new default-on checks mirroring common IDE inspections — real-bug guards (mutable default arguments, `is`/`is not` against a literal or collection, always-true `assert (cond, "msg")` tuples, duplicate dict-literal keys, `return`/`break`/`continue` inside `finally`, bare `except:`,
  unreachable code after a terminal statement, `x = x` self-assignment, `raise NotImplemented`) and style/redundancy warnings (placeholder-less f-strings, `== None`, `== True`/`== False`, negated `in`/`is` comparisons, `type(x) == T`, unused `except … as e` bindings, redundant `.keys()` in for-loops). No runtime behaviour change.
- Dependencies — bumped the in-browser Tailwind runtime (`@tailwindcss/browser` 4.3.0 → 4.3.1), the dev-only JS linter (`eslint` 10.4.1 → 10.5.0), and its globals table (`globals` 17.6.0 → 17.7.0). `package.json` keeps its `"*"` ranges (the lockfile pins the resolved versions); the committed `node_modules/` subtrees were updated to match.

## [1.6.0] — 2026-06-10

Sixth MINOR cut on top of `1.5.0` — rolls up **326 closed issues** under the 1.6.0 milestone (211 enhancements, 115 bug fixes). Every entry shipped to the live deploy as a PATCH bump on the daily CI cadence; this MINOR bundles them under a single tag for rollback / changelog purposes.

### Highlights

- Major app-integration expansion — new per-app integrations wired end-to-end for Plex, Jellyfin, Emby, Tautulli, Tdarr, Tracearr, Kavita, Seerr (Overseerr / Jellyseerr), AdGuard Home Sync, ddns-updater, Apprise and Forgejo, each following the per-app encapsulation pattern with editor + extras partials, catalog templates, icons and AI skills — a major expansion of the per-app integration roster.
- *arr stack & transcoding — Sonarr / Radarr / Lidarr / Readarr / Prowlarr / Bazarr / qBittorrent extras, Prowlarr add-indexer from AI / Telegram, and a full Tdarr workflow (check-bloated, requeue-bloated, requeue-failed) with background scans, auto-poll, measured ETAs and rich per-file result UIs.
- Apps page & custom dashboard — "By app" cards redesigned (logo left, content right), multiple named custom-dashboard views with per-view private/public visibility + edit permissions, per-app data-cache TTL configurable in the app, and per-app action (skill) buttons gated on the per-instance "show extras" toggle.
- Credential-safe media art — a new per-app authenticated image proxy (`/api/services/{host}/{idx}/image-proxy`) fetches posters and avatars through each app's own credential so it never reaches the browser DOM, with an SSRF guard and a 10 MB / 1-day cache (Plex / Tautulli / Bazarr / Seerr / Forgejo art).
- Telegram bot — a new `/skills` roster plus dynamic per-app `/<skill_id>` commands (e.g. `/run_speedtest`, `/adguard_status`), expanded command help + arg-skill handling, AI free-text grounded in real fleet state, per-pending-skill polling so long background jobs (e.g. Tdarr requeue) report completion automatically, and destructive-action confirm gating that honours each surface's policy.
- Stats dashboard — slow-query investigation plus event-loop-blocking fixes, chart memoization, Samples KPIs + i18n, and a performance pass that chunked / offloaded the retention prunes.
- Prayer Times & Weather — prayer reminders (a notification N minutes before each prayer, per-user opt-in with per-user medium selection across in-app / Telegram / Apprise), Prayer-Times admin fixes, and weather-sampler additions.
- AI assistant — answers per-host telemetry questions directly and auto-resolves a single matching host; host-status accuracy fix so it no longer mislabels reachable "problem" hosts as Down.
- HTTP / Service probe correctness — UDP + legacy-TLS endpoint handling, SNI / TLS unrecognized-name fixes, the Accepted-status-codes (CSV) field no longer clearing on keystroke, and open-as-URL port links no longer appending health-check probe paths.
- Stability & performance — the tracemalloc default-ON crash-loop root-caused and fixed; SPA perf work (xterm.js lazy-load, `x-show` → `x-if` unmounting of costly subtrees, sprite-preload + requestAnimationFrame violation cleanups); per-app first-load paint fixes.
- Hosts & discovery — port-scan default coverage extended to common TCP + UDP service ports, an Asset-Inventory collapsible JSON-tree viewer, Discovery-wizard improvements, scan-only port surfacing, and Apps-instance grouping (by host / service / none).
- Security — CodeQL SSRF + path-injection findings resolved, plus UTF-8 encoding hardening on file reads.
- Provider chips, icons & status pills + cross-app polish — unified Test-connection component, reload-button consistency, app-extras presentation unified across all apps, Public-IP widget country-flag display (new `flag-icons` dep), and a top-bar recent-tabs privacy fix (a user only ever sees their own tabs).

### Telegram bot

- Telegram `/help` curation -- hide /link for already-linked users, gate /ip on `tuning_public_ip_enabled`, s... (#1079) [Enhancement]
- Telegram AI free-text non-response + missing "Thinking" indicator (#1087) [Bug]
- Notification test messages -- include the provider name so Apprise vs Telegram test fires are distinguishable (#1119) [Enhancement]
- Telegram AI fixes (the web / system AI path was already correct -- it runs the two-round tool loop; this en... (#1141) [Bug]
- AI blind to app skills -- ROOT CAUSE behind "show me the latest speed test -> integration not configured" i... (#1147) [Enhancement]
- AdGuard Home per-app integration (backend module + APP-LEVEL aggregated extras + fleet skills + AI/Telegram) (#1159) [Enhancement]
- Telegram /help "App skills" + per-app SKILL slash commands (#1161) [Enhancement]
- Prayer Times card + AI/Telegram prayer-times & Hijri-calendar answers (#1174) [Enhancement]
- Prayer reminders — send a notification N minutes before each prayer, per-user opt-in with per-user medium s... (#1182) [Enhancement]
- HTTP/service probe-failure notifications ignored a user's per-channel Profile routing and still fired to Te... (#1186) [Bug]
- Telegram "Test connection" was broadcasting the probe message to EVERY chat in the telegram_chat_id CSV (#1189) [Bug]
- Per-app skill commands (and /whoami-style commands) in Telegram AI replies were copyable-only, not clickabl... (#1190) [Enhancement]
- Telegram AI Seerr suggestion-filter fixes (two related fixes, merged): (A) "exclude movies from Spain and D... (#1191) [Bug]
- Telegram /help — collapse the App-skills section to ONE tappable entry per app (#1198) [Enhancement]
- Telegram /hijri — the Gregorian date now follows the user's profile date format (was ISO, e (#1207) [Enhancement]
- Telegram /prayer — prayer clock times now follow the user's 12h/24h profile format (were always 24h) (#1208) [Enhancement]
- Telegram /moon — moonrise/moonset times + the 'Next 2 days' outlook dates now follow the user's profile format (#1209) [Bug]
- Telegram /cleanup — the reply now NAMES the containers being removed (was just a count) (#1211) [Enhancement]
- Prowlarr add-indexer from AI/Telegram (new write capability on the existing Prowlarr app).(not just read):... (#1237) [Enhancement]
- New Telegram /skills command -- the per-app skill roster on its own (the '🧠 App skills (tap an app to see i... (#1239) [Enhancement]
- Telegram-AI skill replies showed literal special characters (e.g (#1240) [Enhancement]
- Telegram command help -- arg-skill commands no longer paste a placeholder (#1248) [Enhancement]
- Wire qBittorrent as a per-app integration -- SINGLE-instance per chip (NOT fleet) so 2+ instances each rend... (#1250) [Enhancement]

### Stats dashboard

- service_probe / http_probe now render as ACTIVE provider chips (with stats), not muted (#1047) [Bug]
- Stats -> Samplers sub-tab icon -- was `icon-activity` (same as Network sub-tab), now `icon-loader` so the t... (#1075) [Enhancement]
- Slow-query log line -- caller-site identification (#1078) [Bug]
- Stats Incidents header -- range-picker + reload clipped off the right edge (should stay fully visible like... (#1110) [Bug]
- Stats section findings, worked one-by-one (#1111) [Enhancement]
- Unified the Admin -> AI Usage dashboard time-range filter with the Stats -> AI Cost picker (#1114) [Enhancement]
- Stats -> Database growth projection now grounded in real measured history (was a synthetic +0.5%/day stub o... (#1133) [Enhancement]
- Sampler vs Stats Samples/Samplers drift audit (#1136) [Enhancement]
- Bug fix: Stats -> AI Cost showed no data while Admin AI did (#1137) [Bug]
- Stats slow_query log warnings -- investigated + one event-loop-blocking fix (#1140) [Bug]
- Slow-query / service_sampler perf batch (#1152) [Enhancement]
- Apps edit-instance editor polish: (a) 'Show extras (UPS stats etc.)' label (#1160) [Bug]
- Apps page — keep AdGuard / Pi-hole fleet ACTIONS in the app drawer only; the Apps-grid card shows STATS only (#1199) [Enhancement]
- Stats — added an 'Apps with extras' card after the Apps card (#1214) [Enhancement]
- A11y + i18n pass across the Apps / Stats / shared surfaces (#1235) [Enhancement]
- Stats dashboard -- add 6 quick-summary cards surfacing the headline number from the deeper Stats sub-pages... (#1243) [Bug]
- Seerr app -- expanded request stats on the card/extras (#1247) [Enhancement]
- Added the 6 missing stats.samples.kind_* i18n keys (kind_stats='Container stats', kind_host_beszel_services... (#1263) [Enhancement]
- Stats -> Database growth projection now tracks the recent pace instead of over-reading (#1266) [Bug]
- Performance-review pass — chunked/offloaded every retention prune, memoized the Stats charts, closed the au... (#1284) [Enhancement]

### Prayer Times & Weather

- Weather provider overhaul + moon-phase widget + per-widget refresh + bookmark icon-URL field (#1070) [Enhancement]
- Weather fetch silently masked WeatherAPI in-body errors -> null history rows + empty widgets (#1097) [Bug]
- Weather admin UI polish + weather/moon stale-fallback display (#1099) [Bug]
- Weather widget 4x1 -- show the full user-configured forecast-day count instead of capping at 4 (#1118) [Bug]
- Prayer Times admin fixes. (A) Migrated the Service-enabled master toggle from a TUNABLE (tuning_prayer_time... (#1175) [Bug]
- Prayer-times custom-dashboard widget (#1177) [Enhancement]
- Prayer Times admin tab now has a "Recent samples" DB history panel mirroring Weather/Public IP (#1180) [Enhancement]
- Hard rename: the per-user topbar "Weather location" is now the shared "Your location" (userLat/userLon/user... (#1183) [Enhancement]
- Prayer-times topbar widget (#1193) [Enhancement]
- Prayer reminders — Fajr reminder silently skipped for users east of UTC (#1202) [Bug]

### Speedtest

- Speedtest Tracker app -- full encapsulation under per-app file structure (#1077) [Enhancement]
- App-skill framework + Speedtest run_speedtest skill -- the first of a per-app AI-skill pattern (#1144) [Enhancement]
- AI speedtest skill — live "show latest" + the web-dispatch bug that blocked it (#1154) [Bug]
- App-drawer speedtest skill result -- download / upload icons now render in distinct colours (#1162) [Enhancement]
- Speedtest averages window made a per-instance setting + label clarified (#1164) [Enhancement]
- App "Show extras" unified into ONE bidirectional control across the gear-flip card settings + the Admin ->... (#1165) [Enhancement]
- Bazarr app integration with extras (per-app encapsulation pattern, like Speedtest/APC) (#1185) [Enhancement]
- APC app card — show a loading/error/empty placeholder on the Apps tile like Speedtest (#1201) [Bug]
- Speedtest result image in the app drawer is wider (200px -> 350px) -- it's a detailed chart, not a small po... (#1262) [Bug]
- Speedtest result image clipped off the right edge in the app drawer on mobile (operator screenshot: the SPE... (#1276) [Bug]

### Media requests (Seerr)

- Seerr (Overseerr / Jellyseerr) app integration + AI movie request/suggest + TMDB wiring (#1187) [Enhancement]
- App cards: show the running app version (like Seerr/Bazarr) on AdGuard Home + Pi-hole (#1188) [Enhancement]
- App drawer Seerr "suggest a movie" result was unusable: the prose lines (movie overview / "Say request …")... (#1192) [Bug]
- Seerr 'suggest a movie' — widen the candidate pool for heavily-filtered users + make it operator-tunable (#1197) [Enhancement]
- Seerr suggest-a-movie — added a top-billed cast line (#1215) [Enhancement]
- TMDB poster images in the AI skill panel (Seerr suggestions) rendered as DIRECT image.tmdb.org links, which... (#1232) [Enhancement]
- Seerr -- new "List requests" skill (seerr_requests) lists the actual request TITLES (with year) in the queu... (#1242) [Enhancement]
- Bug fixes in seerr / prowlarr / qbittorrent / snmp / port_scanner_udp / webauthn (#1273) [Bug]

### Media servers (Plex, Jellyfin, Emby, Tautulli)

- Wire Plex as a per-app integration (logic/apps/plex.py + registry + static/js/apps/plex.js + _registry + pl... (#1245) [Enhancement]
- Wire Tautulli (Plex monitoring + statistics) as a per-host app, full encapsulation like Kavita (bespoke aut... (#1253) [Enhancement]
- Plex/Tautulli media-display fixes (3 operator-reported): (1) Plex AND Tautulli 'Recently added' grouped onl... (#1260) [Enhancement]
- Wired Tracearr (Plex / Jellyfin / Emby fleet monitoring + account-sharing detection -- github.com/connorgal... (#1267) [Enhancement]
- Plex 'What's playing on Plex' skill -- enhance the UI from a single text line per stream to the rich-item c... (#1274) [Enhancement]
- Tautulli 'Who's watching now' skill -- same rich-item enhancement as the Plex now-playing one (operator: 'd... (#1275) [Enhancement]
- Wired Jellyfin (open-source media server -- github.com/jellyfin/jellyfin) as a per-app integration followin... (#1278) [Enhancement]
- Added Emby as a new app template + wired the Emby application end-to-end (operator: 'add emby as a new app... (#1279) [Enhancement]

### *arr stack, downloads & transcoding

- qBittorrent catalog template port changes (#1040) [Enhancement]
- Radarr app integration (movie library manager) (#1203) [Enhancement]
- Bazarr — wired meaningful skills beyond status (#1210) [Enhancement]
- Sonarr app integration (TV-series manager) (#1213) [Enhancement]
- Wired Lidarr (music *arr) as a per-host app, full encapsulation like Sonarr/Radarr (#1222) [Enhancement]
- Radarr/Sonarr/Lidarr extras (#1224) [Enhancement]
- Wired Readarr (book/audiobook *arr) as a per-host app, full encapsulation like Lidarr/Sonarr/Radarr (#1226) [Enhancement]
- Release dates in *arr upcoming/calendar skills shown as raw ISO YYYY-MM-DD (#1231) [Bug]
- Wire Prowlarr (indexer manager, *arr stack) as a per-host app, full encapsulation like Lidarr/Readarr (it's... (#1233) [Enhancement]
- Wire Kavita (self-hosted digital library / reader) as a per-host app, full encapsulation like the *arr fami... (#1234) [Enhancement]
- Prowlarr app card -- "Apps synced" line restyled from raw text to brand-icon chips (#1249) [Enhancement]
- Radarr 'Upcoming movies' skill result now shows movie POSTERS next to each title (richer drawer UX) (#1255) [Enhancement]
- qBittorrent VueTorrent WebUI check + auto-update AI skills (#1261) [Bug]
- Lidarr + Readarr download-queue posters now resolve reliably (operator: Radarr/Sonarr OK after the remote-f... (#1268) [Enhancement]
- Wired Tdarr (distributed media-transcode automation -- github.com/HaveAGitGat/Tdarr) as a per-app integrati... (#1271) [Enhancement]
- Enhanced the STORAGE display in the *arr app drawers (Radarr / Sonarr / Lidarr / Readarr) -- operator: 'mak... (#1277) [Enhancement]

### DNS, ad-blocking & notification apps

- AdGuard Home catalog template (#968) [Enhancement]
- Pi-hole per-app integration (#1167) [Enhancement]
- App-skill audit-trail gaps closed (surfaced by the review pass; directly affects the Pi-hole + AdGuard flee... (#1168) [Enhancement]
- AI-context ts_display never stamped for AdGuard / Pi-hole `last`: registry.available_app_skills_context rea... (#1169) [Bug]
- Public IP — OmniGrid lagged well behind a dedicated DDNS updater on WAN IP changes (#1205) [Enhancement]
- CodeQL py/weak-sensitive-data-hashing on logic/apps/pihole.py:_sid_key (#1217) [Bug]
- Wired AdGuard Home Sync (bakito/adguardhome-sync) as a per-host app, full encapsulation pattern (#1219) [Enhancement]
- Wired ddns-updater (qdm12/ddns-updater) as a per-host app (#1227) [Enhancement]
- AdGuard Home Sync 'Recent sync logs' skill result is now pretty-formatted instead of a raw JSON dump (#1257) [Enhancement]
- Wired Apprise (caronc/apprise-api -- the notification gateway OmniGrid itself uses) as a per-app integratio... (#1258) [Enhancement]

### Forgejo, Beszel, Pulse, Webmin, Node Exporter & Portainer

- Discovery wizard. Scan a curated host's port table (port-scan results + node-exporter listen ports if avail... (#962) [Enhancement]
- App catalog template batch (Dozzle / Forgejo / MariaDB / PostgreSQL / MongoDB / InfluxDB) + port-scan coverage (#1004) [Enhancement]
- Forgejo + Portainer app-icon render height (too tall vs sibling brand icons) (#1016) [Bug]
- Pulse changelog not displaying -- release-notes resolver `get_release_notes` in `logic/registry.py` require... (#1082) [Enhancement]
- Host-drawer Beszel services -- add a live Refresh that re-probes the hub for fresh per-unit status (#1123) [Enhancement]
- Per-app instance Test-connection now shows a '✓ Last tested Xm ago' chip (parity with Portainer/OIDC) (#1221) [Bug]
- Wired Forgejo (self-hosted Git service -- a Gitea fork) as a per-app integration end-to-end following the p... (#1280) [Enhancement]

### AI Assistant, Cmd-K & Conversations

- Apps discovery exposed to the AI command palette (code-review Audit O) (#983) [Enhancement]
- Public-IP widget in Apps shows no data + IP history persisted to DB for AI questions (#1066) [Enhancement]
- AI answers per-host telemetry questions directly + auto-resolves a single matching host (#1092) [Enhancement]
- Performance -- memoize the AI-sidebar markdown render (#1093) [Bug]
- AI assistant renders inline image previews (#1156) [Bug]
- AI host status — the assistant labelled all 'problem' hosts as 'Down' (7) while the web showed only 1 down (#1212) [Bug]
- AI cleanup count discrepancy (#1216) [Bug]
- Web AI — selecting a skill action (e (#1229) [Bug]
- AI palette can answer 'what was I looking at on the other tab / desktop / phone?' -- the cross-device-hando... (#1238) [Enhancement]

### HTTP probe & Service probe

- Apps HTTP probe now falls back to GET when a service rejects HEAD (#980) [Bug]
- HTTP probe failed with "server rejected the SNI (unrecognized name)" even with verify SSL unchecked (#1037) [Bug]

### Public IP widget

- Public-IP card -- ISP brand-icon graceful-fallback when the matched brand's SVG file doesn't exist on disk... (#1081) [Bug]
- Public-IP change-detection sampler + Admin loading-state (#1096) [Enhancement]
- Public-IP widget no-data + geo-flag fixes (#1108) [Bug]
- Public-IP widget -- 3x1 / 4x1 IP hero too big, hiding country + AS (#1128) [Bug]

### Authentication, passkeys, OIDC & 2FA

- Authentik Test ✗ surfaces actual detail + Test button stays clickable after a failure (#1071) [Bug]
- Authentik admin -- Clear / Copy buttons have different styles; unify them (#1116) [Enhancement]

### Security (CodeQL & token discipline)

- CodeQL SSRF + path-injection findings (#960) [Enhancement]
- CodeQL py/stack-trace-exposure fix at the release-notes handler (main.py api_registry_release_notes) (#994) [Bug]
- CodeQL security alerts #491 + #492 (two fixes) (#1195) [Enhancement]
- Remediated the CodeQL alert 'Use of a broken or weak cryptographic hashing algorithm on sensitive data' (py... (#1283) [Bug]

### Real-time / SSE event stream

- Cross-tab Cleanup sync. **Re-opened for validation (#1023) [Bug]

### SNMP

- SNMP iDRAC (Dell-marked host) timing out (#998) [Enhancement]

### Ping

- Ping Test double-checkmark fix (#1073) [Bug]

### UPS / battery

- Added APC built-in catalog template to `logic/service_catalog.py:_BUILTIN` (#1069) [Enhancement]
- APC app -- per-instance + per-template `Show extras` checkbox (#1076) [Bug]
- APC app card adjustments (5 parts) (#1132) [Enhancement]
- Renamed the .apps-card-ups-value CSS class to the generic .apps-card-stat-value across all 13 app-extras pa... (#1244) [Enhancement]

### Provider chips, icons & status pills

- Host-drawer Apps sub-tab + per-host chip strip (#963) [Bug]
- Dedupe service-chip probe-target resolution into one shared helper (#978) [Enhancement]
- Hosts page: app chips below the provider chips (#995) [Enhancement]
- i18n Audit P — hardcoded chart/chip text (#999) [Bug]
- App-chip icon resolution now prefers the catalog template's icon field over its slug (#1002) [Bug]
- Duplicate app chips on a host (#1026) [Bug]
- Port-chip status dot moved BEFORE the number for parity with Apps (#1039) [Enhancement]
- Unified the faulty/paused provider-chip colour to RED across every surface (#1043) [Bug]
- Host-drawer per-provider chip subtitle restored to STACKED lines (#1059) [Bug]
- App port-chip URL links de-blued (#1060) [Enhancement]
- Egyptian carrier brand icons + canonical-slug consolidation (#1083) [Enhancement]
- Release-notes (stack update "What's new") code chips shattered character-by-character at line wraps -- e.g (#1166) [Bug]
- Host-drawer Timeline range picker (24h/7d/30d) hand-rolls a btn-ghost chip strip with a :class active toggle (#1171) [Enhancement]
- Add app brand icons for GitHub + Google Cloud Source Repositories (GCSR) (#1196) [Enhancement]

### App cards, Apps page & custom dashboard

- Top-level "Apps" view + reusable service templates + multi-port probes (#961) [Enhancement]
- Apps view did not auto-load on page load / refresh (#974) [Enhancement]
- Apps section i18n — route tooltip / latency-unit concatenations through t() format strings (#975) [Bug]
- Apps view not reflecting instance edits (#985) [Enhancement]
- Apps view (main page) group-by-host mode (#987) [Enhancement]
- Apps-view + UI-review-finding batch (#1003) [Bug]
- Per-row apps-count badge on the Hosts view (#1009) [Enhancement]
- Apps-view app-detail drawer 'Show debug' now wired to the Admin -> Debug debug_panel_enabled tunable (+ adm... (#1019) [Enhancement]
- Apps view ("By app" cards) redesigned: 3x app logo on the LEFT, all content to its right (#1020) [Enhancement]
- Apps Custom dashboard — Homarr/Homepage-parity board (Phase 1, fully shipped; folds in the edit/lock + hete... (#1053) [Enhancement]
- Apps Custom Phase-1 polish (#1057) [Enhancement]
- Apps Custom layout not persisted across restart (#1065) [Bug]
- Apps Custom widget + card UX overhaul (#1067) [Enhancement]
- Apps Custom dashboard -- per-card SIZE presets + flip-to-settings UX (#1086) [Enhancement]
- Apps widget + card UI fit (chosen-size responsiveness, round 2) (#1095) [Bug]
- Apps first-load perf -- a batch of first-paint, render-cadence, and reactivity fixes (#1102) [Bug]
- Apps custom dashboard -- MULTIPLE NAMED VIEWS (#1104) [Enhancement]
- Bug: Apps custom-dashboard card/widget HEIGHT preset (short/tall) not persisted on reload -- only the width... (#1120) [Bug]
- Bug fix: Apps custom-dashboard dropdown showed the wrong view vs the one displayed (#1126) [Bug]
- Apps custom dashboard -- duplicate app cards across sections (shadow copies) (#1129) [Enhancement]
- Unsectioned staging tiles double width in Apps edit mode (#1158) [Enhancement]
- apps-card-meta (the grey app description/meta line) sat with a large gap below the app title, worst in the... (#1178) [Bug]
- Apps-with-extras 'Loading …' placeholders now show a subtle spinner before the text (#1218) [Enhancement]
- Apps view — added an 'Extras only' capability filter (#1220) [Enhancement]
- Apps custom-dashboard named "views" -- per-view visibility (private/public) + edit permission (#1246) [Enhancement]
- Apps custom-dashboard tiles now tile flush -- fixed the wasted right-edge gap (#1252) [Enhancement]
- Apps custom-dashboard bookmark tile at 1x1 (half width) now shows its URL (#1256) [Enhancement]
- Topbar/Apps widget 'Updated X ago' now ages from the real data fetch time, not the SPA receive time (#1264) [Bug]

### App drawer, skills & actions

- Docker-link inline actions (#964) [Enhancement]
- App instance editor Link-to-Docker is now a searchable combobox + the Instances table shows a Docker-linked... (#1044) [Enhancement]
- App drawer now renders the per-app extras box (#1143) [Bug]
- App drawer "Probe now" button gave no feedback on click -- a successful probe showed nothing (only an error... (#1146) [Bug]
- App drawer: per-app SKILL buttons moved into their OWN boxed card AFTER the extras box (was crammed into th... (#1149) [Enhancement]
- ai_phrases is shipped-but-DEAD: every per-app SKILL declares ai_phrases but available_app_skills_context em... (#1170) [Bug]
- Unify app skill-button styling across every app (#1194) [Enhancement]
- App drawer skill-result boxes (#1200) [Enhancement]
- App drawer — added a top refresh button (mirrors the host drawer's header refresh) (#1206) [Enhancement]
- Unify app-extras presentation across ALL apps (#1230) [Bug]
- Show-extras toggle -- per-instance for non-aggregate apps + a scope label for aggregate ones (#1251) [Bug]
- Admin -> Apps instance list: added a tiny 'has extra features' indicator (icon-zap, --info accent) next to... (#1254) [Enhancement]
- App drawer 'Open in Stacks' button for Docker-linked apps (#1259) [Enhancement]
- App drawer per-app ACTION (skill) buttons must be gated on the per-instance 'show extras' checkbox, same as... (#1272) [Enhancement]
- Unified the drawer-header close-button height across all drawers (operator screenshot: in the app drawer th... (#1281) [Enhancement]

### App catalog, templates & instances

- TTL'd module-level catalog cache for `_shape_host_apps` (#966) [Enhancement]
- Fix NameError "name '_ops_mod' is not defined" when saving or re-seeding an Apps service-catalog template (#969) [Bug]
- Surface why Apps instances show degraded (#970) [Bug]
- Catalog-pinned apps were never probed (#976) [Bug]
- Apps instance editor + template inheritance (#982) [Enhancement]
- Admin -> Apps Instances grouping (group by host / service / none) (#984) [Enhancement]
- Monitoring / backup agent catalog templates (#988) [Enhancement]
- Discovery wizard no longer proposes a second app for a port another app on the host already owns (#1001) [Enhancement]
- Discovery wizard now shows ALL applicable templates for an unclaimed open port (user-decided design) (#1005) [Enhancement]
- Add Splunk catalog template (8080) (#1012) [Enhancement]
- Port-scanner coverage batch + pinned-app catalog-port union (#1022) [Enhancement]
- Bulk delete for Apps instances (#1031) [Enhancement]
- Built-in catalog template changes now PROPAGATE to existing DB rows (#1032) [Bug]
- App Templates search / filter box (#1033) [Enhancement]
- Apps instance editor: couldn't delete a port + no title icon (#1036) [Enhancement]
- App Instances search box (#1041) [Enhancement]
- Unified the mail icon — the Email (SMTP) catalog template now uses the same icon as host mail (#1045) [Enhancement]
- Added a MySQL catalog template (#1049) [Enhancement]
- Added a Proxmox VE catalog template (#1051) [Enhancement]
- Add an OPNsense firewall catalog template: 80 http + 443 https (Web UI, open_url) (#1055) [Enhancement]
- Catalog-template probe semantics validated + fixed so a healthy app no longer reads 'down' (#1058) [Bug]
- Admin -> Config tunables save/dirty audit + registry drift audit (#1134) [Bug]
- Per-app data-cache TTL operator-configurable IN THE APP (not global Config TUNABLES) (#1173) [Enhancement]

### Drawer, charts & sparklines

- Apps detail + debug drawer (mirrors the host drawer) to diagnose why an app on a host isn't working (#977) [Enhancement]
- Host drawer port-scan -> mapped-app annotation (#989) [Enhancement]
- Copy button in the Apps debug drawer (#1010) [Enhancement]
- Host-drawer Apps "Probe all" button (4th report of "probe disabled" in the host drawer) (#1011) [Enhancement]
- Host-drawer HTTP-probe box 'Latency' value now thousand-separated (#1017) [Enhancement]
- Host-drawer Services/ports: documented asset ports NOT found by the latest port scan now show an alert marker (#1021) [Enhancement]
- Host-drawer FULL-refresh button (#1038) [Bug]
- Node-view sparklines sometimes blank -- two-cause fix (#1089) [Bug]
- Host-drawer Apps -- 'Probe failed' button to re-probe ONLY the down services (#1124) [Bug]
- Container / stack item drawer now shows the RUNNING app version after the name (#1223) [Enhancement]
- Item drawer Placement list showed phantom '? (#1225) [Bug]

### Hosts editor, Host groups & Hosts page

- Apps hosts_config writes routed through a single validated persist choke point (a code-review finding) (#981) [Enhancement]
- Fixed runtime NameError: name 'PortScanIn' is not defined on the port-scan route (#996) [Bug]
- Port scan now always includes the host's configured app/service ports (#997) [Enhancement]
- Pin-to-host picker converted to a searchable/filtering combobox (#1006) [Enhancement]
- Asset port section now surfaces scan-only ports (reverse of the existing scan->asset mismatch marker) (#1008) [Enhancement]
- app-asset.js IDE-warning cleanup (#1015) [Bug]
- Admin -> Hosts HTTP-probe: typed URLs were cleared on Save (#1018) [Bug]
- Port-scan: code DEFAULT_PORTS is now a FLOOR, custom CSV ADDS (no longer shadows) (#1025) [Bug]
- Remove-app-instance confirm popup now names the app + host (was generic) (#1027) [Bug]
- Pin-to-host modal: header pin icon + assign to MULTIPLE hosts at once (#1030) [Bug]
- Discover-on-host wizard polish (#1034) [Enhancement]
- Discover "pin selected" applies ONLY the host's matched ports (#1042) [Enhancement]
- Added port 7680 (WUDO — Windows Update Delivery Optimization peer-to-peer cache) to the port scanner's DEFA... (#1052) [Enhancement]
- Quieted the http_probe no-SNI-retry red-ERROR log noise for reachable-but-SNI-strict hosts (#1061) [Bug]
- Duplicate 'Host sampling paused' notifications -- one host re-notified every redeploy / hosts_config save i... (#1115) [Bug]
- Hosts top-nav red down-host count badge (parity with the Services offline badge) (#1121) [Enhancement]
- Distinct 'resuming' indicator for a just-resumed host (was indistinguishable from paused-in-error -- both red) (#1122) [Enhancement]
- Bug fix: Hosts provider / problem filter pills stopped filtering (#1125) [Bug]
- Bug fix: port_scan_refresh schedule starved hosts (most 5d old, some 22d old, despite a 1d schedule reporti... (#1139) [Bug]
- Apps card multi-host layout -- hosts side-by-side for 2+ host apps (#1163) [Enhancement]
- Port-scan default coverage extended to common TCP + UDP service ports so the app always probes the ports a... (#1181) [Enhancement]
- Hosts page — 'problem' filter showed a count that disagreed with the rendered rows (#1204) [Enhancement]
- Consolidated repeated external-URL/host string literals into a shared typed-constant module (operator asked... (#1265) [Enhancement]
- Admin -> Asset Inventory 'Cached snapshot' preview is now a collapsible JSON tree viewer instead of a flat... (#1285) [Enhancement]

### Admin & Settings pages

- Enforce typed-enum discipline for tunable / setting / env-var key references (#967) [Enhancement]
- Admin -> Apps tab strip restyle for cross-admin consistency (#986) [Enhancement]
- Admin -> Logs file viewer capped at 500 lines (#992) [Bug]
- Relocated three operator tunables out of Admin->Config into the domain sections that govern them (user-requ... (#1098) [Enhancement]
- settings_update audit now shows per-key OLD -> NEW values (#1100) [Enhancement]
- Admin tunables-UI consistency sweep (#1101) [Enhancement]
- Admin-section performance pass -- reactive-flush + event-loop optimisations across the admin surface, landi... (#1103) [Bug]
- Admin Providers -- per-provider collapsible Tunables menus (#1105) [Enhancement]
- Admin panel dirty/undirty corrections -- controls that didn't mark their panel's Save dirty (#1107) [Enhancement]
- Admin master-toggle loading indicator -- consistent spinner + "Loading…" pill on every master-toggle admin... (#1148) [Enhancement]
- Custom Apps edit-mode delete button -> pill (match settings/refresh) (#1157) [Enhancement]
- Admin-page gating consistency batch (#1176) [Enhancement]
- Admin -> Schedules "Create schedule" Kind dropdown now sorted alphabetically by its displayed (translated)... (#1179) [Enhancement]
- Image-proxy disk cache (operator request: cache images so the same picture isn't re-downloaded each view, e... (#1269) [Enhancement]

### Logs view & retention

- logs.py error-classification regex handles Python 3.11+ ExceptionGroup tracebacks (#972) [Bug]
- Thousands separators on ms log values (#1153) [Enhancement]

### Schedules & automation

- Scheduler wedged-run self-heal (#1050) [Bug]

### Notifications & toasts

- Update-stack 'What's new' release notes -- fixed raw HTML tags, GitHub alerts, and double bullets (#1138) [Enhancement]

### Topbar, login & branding

- app-topbar.js -- three IDE inspection findings cleared with genuine code fixes (no suppression) (#1088) [Bug]

### Filters, badges & pagination

- Apps: every app now shows its port pill (was multi-port only) + ports can be CLICKABLE links (#1028) [Enhancement]
- Stacks / Services -- hide the empty header-only table + show a reset-able empty-state when a filter matches... (#1130) [Bug]
- Bug fix: Nodes view kept showing the previous filter's containers after switching filters (#1131) [Bug]
- Apps-page tile refresh pill now spins + disables while the app loads its INITIAL extra/card data (operator:... (#1282) [Enhancement]

### Internationalisation & accessibility

- UI/UX review batch — frontend a11y / i18n / visual fixes, all shipped together (#1054) [Enhancement]
- UI/UX accessibility + token + i18n pass on the Apps surface (the ux-review action pass) (#1094) [Enhancement]
- Extended scripts/audit_html_drift.py with 3 commit-time a11y-structural checks: every aria-modal="true" dia... (#1236) [Enhancement]

### Database / migrations / data

- fmtResponseError migration (#1072) [Bug]
- Extract init_db() out of main.py into its own module (#1109) [Enhancement]
- Keyboard shortcuts — added 3 page jumps + rebalanced the cheat-sheet columns (#1241) [Enhancement]

### Internal cleanup, refactor & bug sweeps

- Consolidated per-sampler numeric-coercion helpers into a shared logic/coerce.py leaf module (a code-review... (#979) [Enhancement]
- app-minor-tools.js IDE-warning cleanup (#991) [Bug]
- PERF: frontend + backend performance optimization pass -- consolidates the perf-review implementation that... (#1013) [Enhancement]
- Code-review fix batch (all LOW findings from the review pass; shipped together) (#1056) [Bug]
- Code-review fix batch from the latest review report (#1064) [Bug]
- UX-review fix-all pass on the latest UX-review report (#1068) [Enhancement]
- Local linter (scripts/lint.py) -- IDE-inspection-mimicking + scripts/install_precommit.py hook installer (#1084) [Bug]
- Lint pre-commit shield -- checked-in, cross-machine, blocks on warnings (#1090) [Bug]
- Timestamp-format drift audit + consolidation (#1150) [Enhancement]

### Other improvements & fixes

- Per-port historical detail (#965) [Enhancement]
- UTF-8 encoding on Path.read_text() / open() calls (#971) [Enhancement]
- Post-split cross-module underscore-symbol wiring (#973) [Bug]
- http_probe TLS unrecognized-name (SNI) error (#990) [Bug]
- npm dev-dep bump: stylelint 16.26.1 -> 17.12.0 and stylelint-config-standard 36.0.1 -> 40.0.0 (package.json... (#993) [Bug]
- Convention-violations review pass (#1000) [Bug]
- Apps "probe not enabled / disabled" diagnosed + debug panel enhanced (#1007) [Bug]
- PERF: replace x-show with x-if on costly subtrees so they unmount when hidden (#1014) [Enhancement]
- Top-bar recent-tabs privacy: a user now only sees THEIR OWN tabs, never other users' (#1024) [Bug]
- Probe correctness for UDP + legacy-TLS endpoints (two user-reported "always down / handshake error" cases) (#1029) [Bug]
- HTTP-probe "Accepted status codes (CSV)" field cleared on every keystroke (#1035) [Bug]
- Open-as-URL port link no longer appends health-check probe paths (#1046) [Enhancement]
- App loading spinners now show a "Loading…" label (#1048) [Enhancement]
- Backend-unreachable top banner (#1062) [Enhancement]
- Service degraded/down counter not displayed (#1063) [Enhancement]
- MAJOR stability fix — tracemalloc default-ON was the crash-loop root cause (#1074) [Bug]
- SPA -- xterm.js lazy-load eliminates steady-state Chromium `[Violation] Added non-passive event listener to... (#1080) [Bug]
- SPA -- requestAnimationFrame violation probe (opt-in diagnostic) (#1085) [Enhancement]
- Sprite-preload "preloaded but not used" console warning fixed (#1091) [Bug]
- Update-stack release-notes popup -- render markdown/HTML annotations + Copy button (#1106) [Enhancement]
- Item/stack icon improvements (#1112) [Enhancement]
- Reload-button consistency (#1113) [Bug]
- Shared Test-connection component (#1117) [Enhancement]
- Moon widget -- phase name cropped at 1x2 / 2x2 (#1127) [Enhancement]
- Clock (digital) widget -- enlarge clock + date/location in 3x2 / 4x2 (#1135) [Enhancement]
- deps(pip): bump python-multipart from >=0.0.29 to >=0.0.30 in requirements.txt (Dependabot dependency bump) (#1142) [Enhancement]
- Remove-containers confirm dialog UI -- long Swarm task-container names (one unbreakable token) sat far righ... (#1145) [Enhancement]
- Run-speed-test skill observability (#1151) [Bug]
- Release-notes renderer now handles git-cliff / conventional-commit format (#1155) [Enhancement]
- Finish the [06] fleet-module dedup follow-up: after the _common.py fleet helpers, the run_skill dispatch la... (#1172) [Enhancement]
- Stacks/Services tables — long resource name (e (#1184) [Bug]
- Four raw issues fixed in one batch (#1228) [Enhancement]
- History page: a long op target (an ssh_run target is the FULL command -- hundreds of chars) overflowed the... (#1270) [Enhancement]

## [1.5.0] — 2026-05-23

Fifth MINOR cut on top of `1.4.0` — rolls up **162 closed issues** under the 1.5.0 milestone (115 enhancements, 47 bug fixes). Every entry shipped to the live deploy as a PATCH bump on the daily CI cadence; this MINOR bundles them under a single tag for rollback / changelog purposes.

### Highlights

- Telegram bot integration end-to-end — `/link` / `/whoami` / `/weather` / `/host` / `/help` / `/cleanup` / `/version` / `/update` / `/hosts` commands, free-text AI grounded in real fleet state with Thinking-indicator, AI-fallback security gate, multi-chat-id CSV, history-table audit per dispatch, `/update all` correctness pass, AI palette can route notifications to one chat.
- Stats dashboard family expanded — five new sub-pages (Database, Samples, Network, AI Cost, Incidents) with per-table KPIs, per-provider drill-down popovers, daily-INSERT bar charts, fleet-wide throughput KPIs, finance-style ai_jobs view, incident-centric host_failure_events view, deep-link routes, range-pickers honouring user Formats preference.
- AI palette diagnostic capabilities — multi-round tool-use orchestrator (DB queries + SSH-gated diagnostics), AUTONOMOUSLY diagnoses container-bloat / disk-growth questions via tool-use instead of dispensing shell commands, schedule CRUD actions, `send_notification` action, fuzzy name-matching, refresh / reload aliases, action coverage + dispatch-gap closures.
- HTTP probe + Service probe — 7th + 8th host-stats providers with native HTTP / TLS-cert / DNS health checks, per-host editor, drawer card with status pill strip + TLS-expiry pill + DNS pill, master toggle + alias CSV, one-shot Test endpoint, Test-before-Save gate.
- Provider-chip UX overhaul — per-provider chip click → popover with last-probe result, chip-strip vocabulary legend popover, distinct chip-state colour mapping (paused = blue not grey), chip-rendering consolidation via canonical `_PROVIDER_DEFS` registry, Hosts-view chip strip moved to its own line under the row subline.
- Drift-from-baseline + Drift-chip — schema `host_baselines(host_id, metric, median, iqr)`, in-place reconcile, drift indicator on Hosts rows with sparkline + drift-chip UI enhancement.
- Multi-tab activity sync + Reproduce-here handoff — desktop tab's filter / drawer / sub-tab state can be mirrored into a phone in one click; richer per-tab state surfaces under the user-avatar menu.
- Settings-as-Code + Config Backup — new admin tab + schedule kind to back up + restore the operator-tunable admin configuration; saved-snapshots table matches Admin → Backups styling.
- Telegram + AI cross-cutting plumbing — every authorised Telegram command writes ONE history row, AI free-text calls log into `ai_jobs` + `history`, AI palette context carries time + weather, free-text replies honour `tuning_ai_max_tokens`.
- Sortable tables fleet retrofit + per-tab tunable search affordance + Admin → Logs pattern-filter axis — operator-typed search filters tunables across Admin / Providers tabs; logs filter strip gained pattern chips (auth_cooldown / probe_timeout / sql_drift / provider_paused / ws_disconnect / sampler_skip / cors_csrf).
- Internal modularisation — split `static/js/app.js` (~40k lines) into native ES modules (no build step); EnvKey + Tunable enum families replace bare-string keys for IDE jump-to-definition + autocomplete + typo detection; defer chart rendering until host drawer opens.
- Stack-update + Single-update popups now carry blast-radius preview + release-notes integration (fetched from registry image labels), Switch-to-tag affordance generalised across container + Portainer-deployed Swarm services, Recreate-silent-success detection for external containers.

### Telegram bot

- Telegram notification medium (#866) [Enhancement]
- Telegram notification medium (#867) [Enhancement]
- Telegram Phase 2.2 — user mapping + /weather + /whoami + /link + AI fallback + security gate (#868) [Enhancement]
- Notifications admin — Save-button split + Telegram link admin datatable + /hosts grouped lists + weather re... (#869) [Enhancement]
- Profile → Telegram card now auto-refreshes when `/link` or `/unlink` runs in Telegram (#871) [Bug]
- Telegram free-text AI replies now honour `tuning_ai_max_tokens` instead of a hardcoded 512 cap (#872) [Bug]
- Telegram `/cleanup` command (#874) [Enhancement]
- Telegram AI free-text is now grounded in real fleet state (#875) [Enhancement]
- Telegram AI now shows a "Thinking…" placeholder + native typing indicator while the model is running, then... (#876) [Bug]
- Telegram free-text AI calls now log into the `ai_jobs` table (Admin → AI Usage dashboard) and the `history`... (#877) [Enhancement]
- Every authorised Telegram command now writes ONE row into the `history` table at the dispatcher level (#878) [Enhancement]
- Telegram `/host <target>` command (#879) [Enhancement]
- Telegram `/help` now lists every command + groups aliases inline on one line (#880) [Enhancement]
- Telegram `/link` now detects an already-linked sender and refuses with a clear message before falling throu... (#882) [Bug]
- Telegram AI palette context now carries current time + (when configured) weather, closing the gap that made... (#883) [Enhancement]
- Telegram bot improvements (#888) [Enhancement]
- Lint + audit-trail + Telegram-command-correctness sweep (#891) [Bug]
- Telegram chat_id CSV — accept multiple authorised chats (option 2) (#892) [Enhancement]
- Telegram admin tab — merge Test Connection + Save toasts into one feedback box (#893) [Enhancement]
- Telegram /update preview wrongly includes orphan-type containers (#895) [Bug]
- Telegram AI gave inaccurate host status (#898) [Bug]
- Notifications admin Save UX split + Telegram AI host-status reconciliation + Test-pass optimistic stamp (#900) [Enhancement]
- Telegram `/update all` (and SPA bulk update) (#913) [Bug]
- Telegram `/version` build-time line now honours the sender's date/time format pref + deployment TZ (#915) [Bug]

### Stats dashboard

- Stats → AI Cost — added a bar-chart visualisation of the existing `avg_response_time_trend` data (backend a... (#812) [Enhancement]
- Stats section in the user-avatar menu (#816) [Enhancement]
- Stats Dashboard — new Database sub-page (#821) [Enhancement]
- Stats — new Samples sub-page with per-table KPIs (#823) [Enhancement]
- Stats → Database polish — Rows column populated + thousands separator + chart gridlines (#824) [Enhancement]
- Stats — new Incidents sub-page (incident-centric view of host_failure_events) (#826) [Enhancement]
- Stats — new AI Cost sub-page (finance-style view of ai_jobs) (#827) [Enhancement]
- Stats — new Network sub-page (fleet-wide throughput KPIs) (#828) [Enhancement]
- Stats data wired into AI palette context (#829) [Enhancement]
- Stats deep-link routes — `/stats` + `/stats/<sub>` page-refresh returns 404 (#830) [Enhancement]
- Stats → Network — burst-rate table now follows the page's selected range (#833) [Enhancement]
- Stats charts loading effect (#834) [Enhancement]
- Stats → Samples — per-provider drill-down popup landed (#844) [Enhancement]
- Stats → Samples — added `<hr>` separators around the "Per table breakdown" section AND a new bar-chart sect... (#855) [Enhancement]
- Stats page rendering blank -> root-caused as a TWO-bug interaction (#884) [Bug]
- Stats sub-tab section-range pickers (#909) [Enhancement]
- Stats charts — every x-axis date label now honours the user's Formats preference (#910) [Enhancement]
- Native HTTP / TLS-cert / DNS health probe provider (7th host-stats provider) (#925) [Enhancement]
- Stale "Host stats" terminology cleanup + Pulse/Webmin tab-label i18n fix (#941) [Bug]
- i18n concat-shape sites migrated to canonical template-with-placeholders shape across the Stats dashboard t... (#947) [Enhancement]
- Stats dashboard grid-template extracted from inline `style=` to `.stats-card-grid` class (#948) [Enhancement]
- Bug batch — three user-flagged regressions caught after the per-chip popover + chip-strip legend + Stats →... (#956) [Enhancement]

### AI Assistant, Cmd-K & Conversations

- AI palette: schedule CRUD actions (operator-requested follow-up to the retag_image AI dispatch) (#810) [Enhancement]
- AI conversation history not preserved across different computers (#814) [Enhancement]
- Admin → AI Integration dashboard popups (#815) [Enhancement]
- AI sidebar mode select aria-describedby (#832) [Enhancement]
- AI palette dispatch gaps closed (#835) [Enhancement]
- i18n missing-key batch + Cmd-K verb-overlap fix (a) added 24 `command_palette.action.*` keys for the newly-... (#837) [Enhancement]
- AI palette refresh / reload aliases (#840) [Enhancement]
- AI palette name-matching — fuzzy search + forward stack field + raise item cap (#849) [Bug]
- History → AI-Diagnose button on error rows (#856) [Enhancement]
- AI palette system prompt — taught the AI how to diagnose "Collecting data" sparkline placeholders (#863) [Bug]
- AI palette action coverage + Portainer/asset-inventory/NE TUNABLE wiring discipline (#865) [Enhancement]
- AI reports wrong host count -> answers with the prompt-sample cap (30) instead of the actual fleet size (#886) [Bug]
- AI palette — new `send_notification` action lets the operator route a custom (operator-typed) message to ON... (#899) [Enhancement]
- AI palette deeper diagnostic capabilities (#902) [Enhancement]
- AI palette diagnostic tools (#906) [Enhancement]
- AI palette now AUTONOMOUSLY diagnoses container-bloat / disk-growth questions via tool-use instead of dispe... (#916) [Enhancement]
- SPA hint when AI provider times out without fallback engaging (#924) [Enhancement]
- app-ai.js noinspection-strategy revised + 5 fire-and-forget call sites made explicit (#939) [Bug]

### HTTP probe & Service probe

- Hosts view — Ping (HTTP probe) provider icon missing from the per-host provider-chip strip in the row header (#928) [Bug]

### Authentication, passkeys, OIDC & 2FA

- Portainer + OIDC test buttons (#820) [Enhancement]
- Lint-discipline batch — `_safe_int` / `_safe_float` / `_int_or_none` / `_float_or_none` helper pattern adop... (#890) [Bug]

### Security (CodeQL & token discipline)

- CodeQL `py/path-injection` alert on `api_serve_avatar` (#808) [Bug]
- CodeQL `py/path-injection` on `/api/admin/config-backup/saved/{name}` family (#817) [Enhancement]
- fixes — visual + CSS token discipline (#901) [Enhancement]

### Real-time / SSE event stream

- SSE cross-tab self-filter gap closed for `port_scan:completed` (#838) [Enhancement]
- Admin → Config Backup — Saved snapshots table now matches Admin → Backups table styling for cross-tab consi... (#853) [Enhancement]
- Multi-tab activity sync panel shipped (#857) [Enhancement]
- Tab-activity richer state + Reproduce-here handoff (#905) [Enhancement]

### SNMP

- SNMP gate consistency — chip + chart-mount + bar-capability all consume the SAME strict `_snmpHasProbeTarge... (#805) [Bug]
- Host status taxonomy false-positives — SNMP-mapped + _stale_fields fixes (#907) [Bug]

### UPS / battery

- Hosts page CPU bar locked at full red on APC UPS (and similar UPS / printer / dumb-network-gear hosts that... (#860) [Bug]

### Beszel, Pulse, Webmin, Node Exporter & Portainer

- Hosts-page header — add Portainer "Open" button alongside the existing Beszel + Pulse buttons (#803) [Enhancement]
- Container recreate fix — `_do_update_container` POSTed to `/containers/{id}/recreate?PullImage=true` with N... (#806) [Bug]
- Pulse + NE sample-interval tunables with inherit semantics shipped (#843) [Enhancement]
- Switch-to-tag affordance now available for Portainer-deployed Swarm services (was previously container-only) (#922) [Bug]

### Provider chips, icons & status pills

- 5G + FTTH router brand icon refresh (#798) [Enhancement]
- Host drawer enabled-agents chip (#842) [Enhancement]
- Host-row sparkline + drift-chip UI enhancement (#854) [Enhancement]
- Toolbar provider chip visibility now gates on CONFIGURED hosts, not probe-succeeded hosts (#926) [Bug]
- Admin → Hosts per-row provider chip strip (#934) [Enhancement]
- SPA chip-rendering consolidation + Hosts view chip-line layout (#936) [Enhancement]
- Per-provider chip click → small popover with most-recent probe result (workflow-compressor; no new backend... (#951) [Enhancement]
- Provider chip-state vocabulary popover (#952) [Enhancement]
- Provider chip-state colour distinctness (#957) [Bug]
- Profile → Notifications per-category provider chips now always render on their own line below the category... (#959) [Enhancement]

### Drawer, charts & sparklines

- Host drawer charts — X-axis flips to MMM-d (e (#813) [Enhancement]
- Host drawer Temperature + GPU Power Draw charts stuck on "Collecting data" when local samples lack temps/gpus (#825) [Bug]
- Host drawer charts — range-aware x-axis tick density (#845) [Enhancement]
- Drawer-chart bucketing — unified 120-point density across every host-drawer time-series endpoint (#846) [Bug]
- Two operator-flagged drawer-region cleanups (#847) [Bug]
- Debug panel for Stacks / Services / Nodes drawers (mirrors the host-drawer panel) (#861) [Enhancement]
- Idle-item "Collecting data" false-positive on 0% CPU services (#862) [Bug]
- Shared `og-range-picker` Alpine component template + multi-pass include expander (#903) [Enhancement]
- Service / container drawer now surfaces every exposed port with a clickable external link (#917) [Enhancement]
- Host-drawer chart `Last sample Xm ago` label now reflects newest raw-sample age regardless of window (#927) [Bug]
- Defer chart rendering until host drawer opens (#932) [Enhancement]
- Drawer-heading font-size token family extended for the 16-18 px range (#942) [Enhancement]
- SPA modules noinspection blocks expanded to match the categorical pattern across `app-charts.js`, `app-noti... (#943) [Bug]
- RTL flip for drawerNode + drawerItem + `.host-drawer` (#944) [Enhancement]
- Shared og-range-picker ARIA contract corrected (#946) [Enhancement]
- Asset-source SVG indicator in the host drawer header gained a screen-reader-readable accessible name (#949) [Enhancement]

### Hosts editor, Host groups & Hosts page

- Standalone containers on worker nodes (#804) [Bug]
- Retag affordance generalised — "Switch to :latest" becomes "Switch to tag…" (#807) [Enhancement]
- Single-update popup release-notes integration (#848) [Enhancement]
- Stack-update confirm dialog now carries a blast-radius preview (#851) [Enhancement]
- Drift-from-baseline indicator on Hosts rows (#859) [Bug]
- Consolidate the `hosts_config` JSON parse skeleton across 10+ sampler / consumer sites (#896) [Enhancement]
- Problem-hosts triage filter (#904) [Enhancement]
- Host status taxonomy false-positive (#908) [Bug]
- Recreate-silent-success on external containers (#914) [Enhancement]
- HTTP-probe per-host editor (#929) [Enhancement]
- Port-scan schedule fired every cadence-tick but EVERY host fell into `skipped["disabled"]` because the sche... (#933) [Bug]
- Removed redundant "N providers" / "2 providers" subline text from the host card on the Hosts view (#940) [Enhancement]
- Hosts view desktop grid — Disk column width parity with CPU + Memory; freed space reallocated to the Host (... (#945) [Bug]

### Admin & Settings pages

- Settings-as-Code — new admin tab + schedule kind to back up + restore the operator-tunable admin configurat... (#809) [Enhancement]
- Admin polish batch — three operator-flagged UI consistency passes shipped together (#811) [Enhancement]
- Audit log date filters honour the user profile date format (#818) [Enhancement]
- Test Connection buttons across admin (#819) [Enhancement]
- Stuck-disabled admin reload buttons (#822) [Bug]
- Admin write-actions audit-trail (#831) [Enhancement]
- Plain-settings escape hatch migration (#836) [Enhancement]
- TUNABLES coverage gap audit batch (#839) [Enhancement]
- Admin audit-trail coverage batch (#841) [Enhancement]
- Two new TUNABLES promoted from hardcoded constants (#852) [Enhancement]
- Tunable enum replaces bare-string tunable keys for IDE jump-to-definition + autocomplete + typo detection (#873) [Enhancement]
- Admin checkbox + table loading UI canon (#889) [Enhancement]
- Switch host_failure_events (incidents) from "keep forever" to a tunable 90-day default retention (#897) [Enhancement]
- Shared `<og-tab-strip>` partial (#950) [Enhancement]
- Admin → Logs filter strip gained a third axis (pattern) alongside the existing source-tag + severity filters (#953) [Enhancement]
- Sortable tables fleet retrofit (#954) [Enhancement]
- Per-tab tunable search affordance (#958) [Enhancement]

### Schedules & automation

- Incidents (host_failure_events) is no longer pruned (#885) [Enhancement]
- Schedule "Last execution" column displayed the WRONG fire-time after a container restart (#937) [Bug]

### Notifications & toasts

- Notifications popup — cluster-pivot toggle (#858) [Enhancement]
- Notification template `{time}` placeholder now renders against the recipient's `ui_prefs.datetime_format` i... (#870) [Enhancement]

### Topbar, login & branding

- Profile → Topbar widgets weather section °C / °F unit preference (#799) [Enhancement]

### Internationalisation & accessibility

- Missing i18n key `admin_hosts.ssh_password_override_placeholder` added to `static/i18n/en.json` (#920) [Enhancement]

### API endpoints & backend helpers

- EnvKey enum + env_get helper (#921) [Enhancement]

### Documentation

- Document GHCR pre-built images (#801) [Enhancement]

### Internal cleanup, refactor & bug sweeps

- Phantom stale-banner cleanup (#800) [Bug]
- batch — three visual-consistency fixes from the an earlier pass (#850) [Bug]
- Fix against the full bug list (#864) [Bug]
- Fixed HTML lint warnings on `static/index.html`: 6× "Namespace 'x-transition' is not bound" + "Element main... (#881) [Bug]
- Fix lint issues in main.py (#894) [Bug]
- IDE-inspector cleanup sweep across `logic/` (#911) [Bug]
- Alpine ReferenceError: rpLeadingLabel is not defined (#918) [Bug]
- main.py lint sweep — real-bug subset (#919) [Enhancement]
- Cleanup (N) button — multi-click bug + stale count (#923) [Bug]
- Code-review batch — bugs + enhancements landed together (#930) [Bug]
- Split `static/js/app.js` (~40k lines) into native ES modules (#931) [Enhancement]
- text-[9.5px] arbitrary Tailwind value re-introduced across 10 sites (#935) [Enhancement]
- Three operator-flagged CSS / loading-state fixes batched together (#938) [Enhancement]
- Stale-terminology lint — CI script greps user-visible surfaces for renamed-section leaks (#955) [Enhancement]

### Other improvements & fixes

- Port-scan known-ports + detected-ports UX polish (#802) [Enhancement]
- Standalone Public-IP / ISP / ASN lookup subsystem (#887) [Enhancement]
- UI busy-state never extended past 3 s (#912) [Enhancement]

## [1.4.0] — 2026-05-10

Fourth MINOR cut on top of `1.3.0` — rolls up **264 closed issues** under the 1.4.0 milestone (196 enhancements, 68 bug fixes). Each item shipped continuously through the PATCH cadence; this MINOR bundles them under a single tag for rollback / changelog reference.

### Highlights

- **AI Assistant** — full conversational sidebar replacing the modal Cmd-K target, multi-provider (OpenAI / Anthropic / Gemini / DeepSeek) with generic `ai_max_tokens` knob, log-context window with secret-pattern redaction, `MEMORY:` / `MEMORY-FORGET:` directives, host-identity enrichment, conversation export (TXT + JSON), Approval / Autonomous mode toggle, jump-to-latest pill, fenced-code-block code panels with copy buttons.
- **Unified Cmd-K / Ctrl-K command palette** — multi-word query support, action commands + AI assistant + Phase 1 bulk operations, multi-action queries, chart-kind heuristics, long-press shortcut overlay.
- **Curated `address` field** — single dedicated probe target across port-scan / ping / SNMP / SSH; resolution chain unified end-to-end (`aliases[id] → <provider>_name → address → SKIP`), drawer port-scan gate with address-required banner.
- **On-demand port-scan provider** — TCP + UDP, scheduled refresh kind (`port_scan_refresh`), default-ports fleet expansion (50+ new ports), section-owned tunables, standalone admin sub-tab placed after SSH.
- **SNMP infrastructure** — vendor-aware walk pruning + signature narrowing, per-host walk serialisation for slow BMC-class agents, per-host `walk_concurrency` override, storage extractor pseudo-FS filter + per-host exclusion list, SNMP-only host main-row visualisation, Test-connection cool-down bypass.
- **Beszel / Pulse / Webmin local sample storage** — Beszel local sample table closes the read-through-only gap (charts no longer empty when the hub's `1m` aggregation tier ages out); sister Pulse + Webmin samplers so Pulse-only hosts get history. node_exporter ZFS multi-dataset pool dedup + camelCase `MemTotal` fix, TrueNAS disk-aggregate fix, Pulse v4 `hosts`-array extractor.
- **Drawer chart polish** — per-host Health Score (0-100) chip + breakdown popover, "What changed" Timeline tab, inline 1h-trend sparklines overlaid on Hosts-row CPU / Memory / Disk stat-bars, gap-detection no-bridge across multi-hour samples, disk-projection chart with confidence-band fork, AI-Assisted Incident Triage Drawer.
- **Hosts-view bulk actions** — multi-host sticky bottom bar, per-host audit rows on bulk pause/resume, partial-failure breakdown toast, `host:bulk_action_applied` SSE event for cross-tab fan-out, step-up reauth gate on destructive admin actions, idle-time progressive fill complementing scroll-driven lazy load.
- **Notifications & Apprise** — in-app notifications feature with cross-tab refresh, per-medium preferences in Profile → Notifications, page UX overhaul, bulk-pattern picker, swarm-agent unhealthy banner + one-click restart, scheduled autoheal with cooldown anchors persisted across container restarts, toast pause-on-hover/focus + explicit copy button.
- **CodeQL security sweep** — `py/full-ssrf` (defence-in-depth shared helper), `js/insecure-randomness`, `py/url-redirection`, `py/clear-text-logging-sensitive-data`, `py/path-injection` (`_safe_avatar_path` + persistent-log endpoints + node_modules path-traversal hardening).
- **i18n + A11Y** — `NOTIFY_TEMPLATE_DEFAULTS` migrated to i18n via new backend `logic/i18n.py` loader, WAI-ARIA radiogroup keyboard nav across the three on-page radiogroups, chart `?` info-bubble fleet-wide a11y refactor, additional accessibility batches.
- **Admin tab refactor** — `static/index.html` admin sub-tabs extracted to per-tab partials under `static/_partials/admin/`, Settings sub-sections to per-section partials, Test-before-Save gating across Portainer / OIDC / Asset Inventory tabs, Settings → Profile → Formats with a user-configurable datetime token grammar that propagates across every date / datetime render.
- **User UI preferences** migrated from localStorage to the DB so theme / sidebar width / drawer pinning / datetime format travel cross-browser + cross-machine. Hardware card section gate accepts snapshot-fallback hits so cached fields stay rendered when every live provider is offline.

### Added

- AI Assistant — multi-turn conversational sidebar (Cmd-K target), multi-provider abstraction (`logic/ai.py:ask_provider` + `ask_provider_with_fallback`), inline charts (`memory_history` / `cpu_history` / `disk_projection`), per-call cost / latency / token-usage dashboard, retry-once-on-overload gate (`AI_RETRY_*` tunables), conversation export to TXT / JSON (gated behind `tuning_ai_conversation_export_enabled`), persistent log-context window (default 7 days, secret-redacted, capped at `tuning_ai_log_context_lines`).
- AI memory — durable per-deployment lessons via `MEMORY:` (append) and `MEMORY-FORGET:` (delete by exact text) directives, backed by the new `ai_memory` SQLite table; admin-only routes `GET / POST / DELETE /api/ai/memory[/{id}]` plus `POST /api/ai/memory/forget`.
- AI palette context enrichment — host telemetry / weather forecast / log context flow into the prompt; `_buildAiPaletteContext` is the single source of truth shared between the modal palette and the sidebar.
- Curated `address` field on every host row — provider-independent probe target consumed by port-scan, ping, SNMP, and SSH (replaces the bare `host_id` fallback that was the source of fan-out-against-non-mapped-hosts regressions).
- On-demand port-scan provider (`logic/port_scanner.py`) — TCP-first with optional UDP companion (`logic/port_scanner_udp.py`); per-host opt-in via `hosts_config[].port_scan = {enabled, ports?, timeout_s?, concurrency?}`; banner-grab via best-effort first-256-byte read; persists to `host_port_scans` (one row per detected open port); emits `port_scan:completed` SSE.
- Scheduled `port_scan_refresh` schedule kind — periodically re-scans port-scan-enabled hosts with oldest-scanned-first selection, per-tick host cap, min-age gate, and per-host parallelism (`tuning_port_scan_schedule_*` tunables).
- In-app notifications — SQLite-backed `notifications` table with per-medium master toggles + per-event admin gates + per-user opt-in/out; Notifications popup behind the user-avatar dropdown with severity / event / unread filters; `prune_notifications` schedule kind for retention.
- Notification template editor — admin-only `/api/admin/notify-templates*` routes; per-event title + body overrides via `notify_template_<event>_title` / `_body` settings; curated `{name}` / `{type}` / `{actor}` / `{host}` / `{time}` / `{error}` / `{status}` placeholder whitelist; live preview + Send-test path.
- `swarm_agent_health` schedule kind — watches the in-process `_agent_health` map; either notify-only (`swarm_agent_unhealthy` event) or auto-restart the Portainer agent service (gated by `tuning_swarm_autoheal_cooldown_minutes`, anchor persisted via `swarm_autoheal_last_restart_ts` so cooldown survives container restarts); first-boot bootstrap creates a default 5-minute schedule when Portainer is configured.
- Settings → Profile → Formats — user-configurable datetime token grammar (default `dd/MM/yyyy, HH:mm:ss`) persisted to `ui_prefs.datetime_format`; the new `_applyDateTimeFormat(d, fmt)` + `_userDateTimeFormat()` helpers route every date / datetime / clock render (`fmtDate` / `fmtDateOnly` / `fmtDateTimeShort` / `tickHeaderClock` / `hostTimelineTimeLabel` / persistent-log freshness / samples-table `fmtTs`) through one shared parser. Time-only renders strip time tokens via `_stripTimeTokens` so a single user pref drives every variant.
- Per-host Health Score — derived from CPU / memory / disk / net / load / errors with a breakdown popover; chip rendered next to the hostname when the underlying provider data is rich enough.
- Host drawer "What changed" Timeline tab — per-host transition log from `host_failure_events` joined with `history` rows where the host was the target.
- AI-Assisted Incident Triage drawer — surfaces clustered failure events from `logic/triage.py` and offers the AI palette as a "explain this" handoff.
- Inline 1h-trend sparklines overlaid on the Hosts-row CPU / Memory / Disk stat-bars (lazy-loaded via IntersectionObserver, with snapshot fallback paint on cold load).
- Hosts-view bulk-action sticky bottom bar — multi-host pause / resume / SNMP-vendor / SNMP-tunables apply, partial-failure breakdown toast, per-host audit rows, `host:bulk_action_applied` SSE event for cross-tab fan-out.
- Step-up reauth gate (`POST /api/admin/reauth`) on destructive admin actions for local-password users; SSO users bypass via `_user_has_local_password` short-circuit.
- WAI-ARIA radiogroup keyboard navigation for the three on-page radiogroups (drawer chart range picker, Health filter chips, stat-bar threshold picker).
- Backend i18n loader (`logic/i18n.py`) — used by `NOTIFY_TEMPLATE_DEFAULTS` migration; reads from `static/i18n/<lang>.json` with English fallback so notification titles / bodies localise per recipient.
- New SSE event types: `host:provider_probing` / `host:provider_done` (per-host probe slice progress), `host:bulk_action_applied` (cross-tab fan-out for bulk Hosts-view actions), `port_scan:completed`.
- New tunables: `tuning_ai_max_tokens`, `tuning_ai_log_context_hours`, `tuning_ai_log_context_lines`, `tuning_ai_retry_*`, `tuning_ai_fallback_max_depth`, `tuning_ai_sidebar_width_px`, `tuning_ai_conversation_export_enabled`, `tuning_port_scan_default_*`, `tuning_port_scan_schedule_*`, `tuning_port_scan_udp_default_*`, `tuning_swarm_autoheal_cooldown_minutes`. Full table in [`docs/guidelines/env_example.md`](docs/guidelines/env_example.md).
- AI sidebar launcher hide — Settings → Profile → Topbar widgets toggle (Cmd-K still opens the sidebar regardless).
- Beszel local sample tables (`host_beszel_samples`, `host_beszel_services`) + lifespan-managed `host_beszel_sampler` so chart queries no longer depend on the hub's transient aggregation tiers.
- Pulse + Webmin lifespan-managed samplers (`host_pulse_sampler`, `host_webmin_sampler`) writing to `host_pulse_samples` / `host_webmin_samples`.
- Pulse v4 `hosts`-array extractor (`extract_pulse_host_stats`) — Pulse-agent-tracked Linux hosts that don't share the PVE-guest schema.

### Changed

- AI sidebar dirty-cue contract — amber ring + Unsaved pulse-dot tied PURELY to `<name>Dirty()`, never gated on `canSave<Name>()`. Earlier iteration coupled the two and suppressed the cue when a post-test edit re-locked the gate; three honest signals beat one mixed signal.
- Admin sub-tab markup extracted from `static/index.html` (≈14k lines) into per-tab partials under `static/_partials/admin/<tab>.html`, inlined at request time by `_render_shell()`'s `<!-- INCLUDE: ... -->` marker expansion. Settings sub-sections similarly extracted to `static/_partials/settings/<section>.html`. Master template down to ≈8k lines (~44% smaller).
- Provider chip state taxonomy normalised — `failing` → `pill-error` (red), `paused` → `pill-muted` (grey), healthy → brand colour. `pill-warning` (amber) is no longer used for either state; visual conflation between "currently producing a recoverable warning" and "auto-paused after repeated failures" was confusing the at-a-glance triage.
- Backend post-merge percent recompute — `_merge_one_host` re-derives `host_mem_percent` and `host_disk_percent` from the final merged `host_*_used` / `host_*_total` after every provider has contributed, so SNMP's naive `total - free` no longer leaks past NE's per-OS-aware bytes accounting. SPA helpers `memPercentOf(h)` / `diskPercentOf(h)` consume the recomputed value first; `fmtPercentLabel(v)` renders 1 decimal across the full range.
- `/api/me` `client_config` now includes `hosts_idle_fill_seconds`, `notifications_page_size`, `stat_bar_warn_pct`, and the AI sidebar / port-scan tunables surface so the SPA reads through one canonical channel.
- Snapshot persistence — `_merge_one_host` writes to `host_snapshots` only when at least one snapshot-eligible field came from a LIVE provider, so the freshness banner ("Last live data Xm ago") matches the chart's "Last sample N ago" instead of resetting on every drawer poll.
- Beszel hub-tier picker — `_pick_stat_type(hours)` selects retention-aware aggregation tiers (`≤1h → 1m`, `≤12h → 10m`, `≤48h → 20m`, otherwise `120m`) so 24h windows no longer return only the last hour.
- node_exporter parser handles `node_memory_MemTotal_bytes` (camelCase) and ZFS multi-dataset pool dedup so disk totals don't multiply by N datasets.
- Webmin extractor suppresses `host_cpu_percent` when any other provider is active (its single-shot `/proc/stat` snapshot is coarser than Beszel / NE longer-window samples).
- Apprise notify dispatch + the new `app` medium fan out via `asyncio.gather(return_exceptions=True)` so a failure in one medium doesn't drop the others; retry-once-on-transient-overload (HTTP 429 / 502 / 503 / 504) gated by the `tuning_ai_retry_*` knobs for AI provider calls.
- Synology dark-theme icon updated to a single-colour white-on-transparent variant; Linux Mint, Apprise, Seerr brand icons added or refreshed.
- Python container base bumped from `python:3.12-slim` to `python:3.14-slim`. Existing call sites updated for `datetime.fromtimestamp(ts, tz=timezone.utc)` / `datetime.now(timezone.utc)` (replacing deprecated `utcfromtimestamp` / `utcnow`).
- CI workflow moved to Node.js 24 ahead of the September 2026 Node 20 removal.
- Drawer-chart range picker (1h / 6h / 24h / 7d) persists across refresh via `localStorage.hostHistoryRange`.
- Topbar refresh spinner now stops when the underlying gather completes (no longer spins forever after a transient error).
- `swarm_agent_unhealthy` notifications fire on TRANSITIONS only — single incident emits one alert + one matching `swarm_agent_recovered`, instead of every cycle.
- TOTP audit rows go through `assert_op_type` so the canonical `op_type` registry catches typos at insert time.
- Notifications retention dial moved from Admin → Process Tunables to Admin → Notifications where users editing notification policy will find it.
- Per-medium notification preferences moved into Profile → Notifications.
- `notify` template defaults now resolve via `NOTIFY_TEMPLATE_DEFAULTS[event][kind]` with DB overrides, and missing placeholders render verbatim (`{key}`) via `SafeDict` rather than raising `KeyError` mid-dispatch.
- UI sprite caching switched from `no-cache` to `public, max-age=31536000, immutable` with content-hash query string.

### Fixed

- Cool-down log lines no longer flag as ERROR — `_severity_for` regex was matching the literal `failed` in cool-down skip messages and turning Admin → Logs red on benign skips. Skip / cool-down / deferred messages now use verbs that don't match the ERROR regex; resolved probe target is included in every log line so back-off tracing doesn't require host_id → alias cross-reference.
- Drawer charts no longer bridge across multi-hour sampling gaps with one fake-smooth line — gap detection inserts a break when consecutive samples are >2× the expected interval apart.
- Stack-header `upd` count no longer inflated by offline / orphan containers carrying stale image digests.
- `_kick_background_gather` returns the in-flight task ref instead of bool, so cold-cache callers `await` the same task the bg-refresh path just spawned (single-flight invariant).
- `_BACKGROUND_TASKS` defensive cap on the strong-ref set fires a WARN log line at the cap so a future spawn-site leak is visible instead of silently growing the set.
- SSE `host:provider_*` events thread `client_id` for self-filter so the originating tab doesn't echo-paint on its own action.
- SSE `host:provider_done` events carry an `ok: bool` outcome hint so the SPA chip can settle into the right post-probe state without a second round-trip.
- Hosts row in-place reconcile — never wholesale-replace `this.hosts` array. Backend transient errors (single tick) preserve the previously-known marker through the blip via `Object.keys(host)`-only assignment in `refreshHostRow`.
- Sparkline post-probe history backfill + flat-zero hide on cold load.
- Port-scan "Scan ports" drawer button stays disabled + spinning until the scan COMPLETES on the backend (was prematurely re-enabling on the queued response).
- Port-scan previous-cycle results are surfaced even when the master toggle is off (read from the persistent table; running NEW scans is still gated).
- Webmin master-toggle disabled-state respected by the section's dirty-tracking helper.
- TrueNAS disk-aggregate over-count from multiple `node_filesystem_*` series sharing one underlying pool.
- AI request-timeout retry honours the fallback chain instead of returning the first 30s timeout to the user.
- AI sidebar typing lag (textarea is now an uncontrolled DOM input with a throttled vanilla JS listener; per-keystroke Alpine reactivity removed).
- Beszel hub-batch single-flight — concurrent /api/hosts/one/{id} callers reuse one hub probe instead of fanning out N.
- AI palette markdown rendering — fenced code blocks render as proper code panels with copy buttons.
- AI weather context — `/api/weather` response now uses compact field names (`temp_c` / `humidity` / `wind_kmh` / `condition` / `forecast`) the SPA actually reads, replacing the verbose Open-Meteo schema that the SPA's `_buildAiPaletteContext` was looking through but not finding.
- AI palette chart-kind dispatch — heuristic correctly picks `memory_history` / `cpu_history` / `disk_projection` from the prompt content; irrelevant disk-projection charts no longer render on non-disk queries.
- Drawer keyboard navigation (←/→ to step through the visible filtered list) no longer re-fires `openHostDrawer` on every press.
- Apprise brand icon — switched to homarr-labs `dashboard-icons/webp/apprise.webp` source with the `<image href="data:...">` SVG-wrap pattern so the resolver's `.svg` extension contract holds.
- Toast notifications — pause-on-hover/focus + explicit copy button (replaces the auto-dismiss-only contract that was eating in-flight reads).
- SweetAlert page-jump on confirm popups — when validation fails on a row that's not on the current admin-editor page, the page-jump runs BEFORE `focusFirstFieldError` so the focus actually lands.
- `<asset-api-host>/admin/api` cache clear on `Type.ShortName` casing variations — `shape_asset` walks every plausible casing so the host drawer's `[<TYPE>]` prefix renders consistently.
- SQLite LIKE-pattern wildcard leak in three host-id sites (timeline + bulk-resume) — host_ids carrying `%` / `_` no longer match unrelated rows.
- Path-traversal guard on persistent-log endpoints + node_modules path-traversal hardening.
- `py/clear-text-logging-sensitive-data` at `logic/events.py:178` — event payloads no longer log secret-bearing fields verbatim.
- Stack-row `_stale` indicator + `cache_refreshing` / `hub_probing` SPA hints surface during the cold-load instant-paint window.
- `host_pulse_sampler` no longer raises `unknown tunable` on every tick (same drift class as the earlier Webmin sampler fix).
- `audit_template_data` placeholder validation rejects unknown placeholders at save time; deprecated placeholders flagged via the `NOTIFY_DEPRECATED_PLACEHOLDERS` map.
- `_clean_host_snmp.walk_concurrency` per-host override accepts the same `(lo, hi)` range as the global `tuning_snmp_per_host_walk_concurrency` (was 1..32 vs 1..16 — admin-set per-host=24 validated fine but global=24 silently clamped to 16).

### Security

- CodeQL `py/full-ssrf` triage across the probe modules — defence-in-depth refactored into a shared `url_safety` helper that classifies hostnames before outbound HTTP fan-out.
- CodeQL `js/insecure-randomness` cleanup at `static/js/app.js` — `Math.random()` fallback replaced with `crypto.getRandomValues` for the per-tab `client_id` and the WebAuthn challenge nonce.
- CodeQL `py/url-redirection` at `logic/oidc.py` — `next` parameter validated against a same-origin allowlist before redirect.
- CodeQL `py/path-injection` at `_safe_avatar_path` — avatar-write path traversal hardened via Path.resolve() + parent-directory containment check.
- Test-before-Save gate on Portainer / OIDC / Asset Inventory admin tabs — Save unlocks only when the form snapshot stamped at last-successful-Test matches the live form snapshot.
- Step-up reauth gate (`POST /api/admin/reauth`) on bulk-destructive admin actions for local-password users.
- `omnigrid.*` container label namespace lockdown — only the curated set (`omnigrid.url` / `omnigrid.name` / `omnigrid.icon` / `omnigrid.hide`) is consumed; arbitrary labels do not flow into the SPA.

### Internal

- Provider-name set canonicalised — `logic/host_metrics_sampler.py:_PROVIDER_PREFIXES` is the single source of truth; `main.py` imports as `_PROVIDER_AUTO_PAUSE_NAMES`. SNMP vendor MIB key set similarly canonicalised at `logic/snmp.py:_VALID_VENDOR_KEYS`. Notification mediums at `logic/ops.py:NOTIFY_MEDIUMS`.
- `op_type` canonical-name registry — `logic/ops.py:OP_TYPES` is the single source of truth; `assert_op_type(op_type)` gates every raw `INSERT INTO history` site so typos can't silently land bad rows. Eight schedule-runner sites in `logic/schedules.py` (gather_refresh / backup / asset_inventory_refresh / prune_logs / prune_notifications / swarm_agent_health / port_scan_refresh / config_backup) and five `main.py` sites (ssh_run / ssh_terminal / port_scan UDP-error / port_scan main / the dynamic-op_type `_bulk_write_history_rows` helper) now stamp `assert_op_type(...)` immediately before the INSERT — previously bypassed the registry so a typo would silently land in the audit table. `config_backup` added to `OP_TYPES` (was the one literal that didn't have a peer in the registry).
- `logic/db.py` + `logic/backups.py` lint sweep — extracted `_walk_hosts_config()` shared helper across the four `curated_*_hosts` functions; narrowed broad `except Exception` clauses to specific exception tuples per failure mode; explicit DB_PATH None guards inside `db_conn()` + `_snapshot_db_to` for type narrowing; tightened settings-version bump exception handling; dropped redundant default-equals-argument noise.
- `logic/ops.py` + `logic/schedules.py` + `logic/telegram_listener.py` lint sweep — moved `_sqlite3` alias to module-top of `ops.py` (was lazy-imported inside 4 try-blocks → PyCharm flagged reference-before-assignment); narrowed broad excepts per failure mode (`(httpx.HTTPError, OSError, ValueError)` for Apprise HTTP, `(sqlite3.Error, OSError, RuntimeError, ValueError)` for sampler IO blocks, `(ZoneInfoNotFoundError, ValueError, OSError)` for timezone resolution, `(asyncio.CancelledError, …)` with re-raise for cancellation-sensitive sleeps); renamed shadowed `e` variables in nested try-blocks; uppercase scope-shadowed `GRACE` locals in `schedules.py` renamed to lowercase `grace` per PEP 8; unused `params` in three runners (gather_refresh / backup / config_backup) renamed to `_params`; redundant `return (duration, status)` parens stripped across 8 sites; redundant `target_stack=None` kwarg-equals-default dropped from `_ops.new_op(...)` call sites; missing docstrings added to
  `Operation` + `Operation.log` + `Operation.done` + `Operation.to_dict` + `new_op` + `persist_history` + every `do_*` handler + `list_schedules`; bare `match.group()` in place of `match.group(0)` in three Telegram regex-sub helpers; the `_MD_ITALIC_STAR` regex's redundant `\*` inside the character class corrected to bare `*`.
- `record_provider_outcome(host_id, provider, ok, ...)` is now the canonical helper at every per-(provider, host) probe boundary — both success AND failure branches stamp `host_provider_last_ok` so the chip's "Updated Xm ago" subtitle populates.
- Section-owned save pattern — every admin tab declares `_<name>SectionTuningKeys()` + `_<name>SectionPlainKeys()` + `<name>SectionDirty()` + `save<Name>Section()` so a Pulse Save no longer re-POSTs every Webmin / Beszel / NE field.
- Auto-pause sweep on lifespan startup — orphan `<provider>:<host_id>` rows in `host_failure_state` + `host_provider_last_ok` are deleted when the host has been removed from `hosts_config` OR no longer has the provider configured.
- Snapshot-first render in `/api/hosts/list` — pre-populates each row with last-known `host_*` fields from `host_snapshots` with `_stale_fields` / `_stale_ts` markers so repeat visits paint instantly.
- `_populate_detected_ports` shared helper — `api_hosts_list` AND `_merge_one_host` read from one helper to surface `host.detected_ports[]` from `host_port_scans`, with no toggle / provider-state gates.
- AI palette context build moved to a single `_buildAiPaletteContext()` method shared by the modal palette and the sidebar; rich records (host metrics, weather forecast, log context) replace bare IDs.
- `static/index.html` sub-8k lines via the per-partial split.
- `tmp/img_*` references stripped from every committed surface — local screenshots are ephemeral; descriptions in prose travel.
- `notes/note_todo.txt` LATER block ordering hardened to ascending `[#NNN]`; sub-section headings now show `(none)` placeholder when empty so "actually empty" is distinct from "section truncated by a bad edit".

### Removed

- `host:row_updated` SSE event retired — `/api/hosts/one/{id}` was the only publisher, and the SPA-side handler caused an SSE infinite loop (read endpoint published an event, handler called the read endpoint, which published another event). Per-host UI updates now flow exclusively through `host:failure_state_changed` (sampler-driven) and the existing 30s polling fallback.
- Admin → Version page removed — pre-fix the route at `GET/POST /api/admin/version` wrote to `/app/VERSION.txt` via a per-file bind mount that no longer exists under image-build deploys. The durable seed path is now: edit repo-root `VERSION.txt`, commit, push — `deploy.yml`'s source-B resolver reads it as the floor.

## [1.3.0] — 2026-05-02

Third MINOR cut on top of `1.2.0` — rolls up **316 closed issues** under the 1.3.0 milestone (232 enhancements, 84 bug fixes). Every entry shipped to the live deploy as a PATCH bump on the daily CI cadence; this MINOR bundles them under a single tag for rollback / changelog purposes.

### Highlights

- SNMP infrastructure (per-port throughput chart, utilization heatmap, total-throughput chart, opt-in per-host enable, tunables, uptime + reboot detection, Memory chart unit alignment).
- Ping host-stats provider end-to-end (per-host TCP/ICMP probes, drawer chart, hosts-table cells, cap_add NET_RAW for ICMP, cool-down skip semantics).
- APC UPS over-time charts (Output Load %, Battery %, Battery Temperature) in the host drawer.
- Drawer chart system polish (time-range picker disables-while-loading + spinner; `Updated Xs ago` freshness hint; first-position counters & state debug panel; full unified-cadence #232 timer + pushOnly gate).
- Provider chips + per-provider styling — chip class refactor, reactive colour application, mono SVG icons in provider tabs, paused-banner with debug-panel jump-link.
- Real-time / SSE polish — third "reconnecting" pill state with amber pulse, freshness-watchdog flips connection state on silent half-open sockets.
- Authentication tightening — passkeys WebAuthn QR-only on macOS root cause + fix (RP-ID), digest-mismatch follow-up, three-front fix shipped, OIDC cookie cleanup on every callback path.
- Body-scroll lock when any drawer is open — eliminates accidental background-page scroll while the operator interacts with the host / item / node drawer.
- Snapshot persistence timestamps now reflect the last LIVE probe (not the last save), so the host card's freshness banner agrees with the chart's "Last sample N ago" instead of refreshing on every drawer poll.
- Settings → Host stats refactor (tab strip with horizontal scrolling preserved + vertical scroll locked).
- Hardware card section gate now accepts snapshot-fallback hits so cached host_cpu_model / host_mem_total / host_disk_total / host_serial / host_model / host_firmware / host_vendor / host_swap_used stay rendered when every live provider is offline.

### Authentication, passkeys & 2FA

- `passkeys_allowed` now returned by `api_get_settings` next to the TOTP-policy fields (#218) [Bug]
- OIDC flow cookie now deleted on every callback path, not just the success branch (#222) [Bug]
- Spinner pattern brought to all Save buttons that were missing it (#293) [Bug]
- requirements.txt — bumped three floor-pinned deps to current PyPI latest (#295) [Enhancement]
- WebAuthn passkey QR-only on macOS — multi-pass investigation, root cause was RP-ID change (#330) [Enhancement]
- Authentication tab now has Enabled/Disabled pill + remaining width outliers across admin tabs unified (#342) [Enhancement]
- WebAuthn RP-ID mismatch detection (#359) [Enhancement]
- WebAuthn `verify_authentication` 0/0 sign-counter check comment rewritten to match actual code behaviour —... (#373) [Enhancement]
- Defensive `.get(key, default)` swap across every `_TOTP_POLICY_DEFAULTS[...]` and... (#492) [Enhancement]

### Real-time / SSE event stream

- Real-time event stream via SSE — replaces the SPA's polling-only "live feel" with a single push channel from... (#228) [Enhancement]
- UX batch — five UX-bugs and five UX-enhancements shipped together (#232) [Enhancement]
- SSE-push host history chart — `host_metrics_sampler.py:_probe_one` publishes `host:history_appended` event... (#234) [Enhancement]
- Live-mode tracing console.logs in `static/js/app.js` (#243) [Bug]
- docs-maintainer agent sweep — five files updated by the agent (api.md got a new "Client config" subsection +... (#249) [Enhancement]
- (CRITICAL) — removed `host:row_updated` SSE publish from `/api/hosts/one/{id}` (#251) [Bug]
- Wired `session:renewed` SSE listener in `static/js/app.js:_initSSE` (#257) [Enhancement]
- Fix — operator-visible amber toast on `:overflow` SSE event (#260) [Enhancement]
- Events-dropped counter chip alongside the SSE pill (#261) [Enhancement]
- Pass `force: true` to `refreshHostRow` from BOTH SSE handlers (`host:row_updated` listener kept for future... (#267) [Enhancement]
- Bounded the SSE per-subscriber `local: asyncio.Queue` (`asyncio.Queue(maxsize=256)`) so a paused/throttled... (#269) [Enhancement]
- SSE heartbeat cadence now operator-tunable via `tuning_sse_heartbeat_seconds` (default 25, range 5-300) (#272) [Enhancement]
- SSE connection lifetime cap now operator-tunable via `tuning_sse_max_lifetime_seconds` (default 21600 = 6h,... (#273) [Enhancement]
- SSE freshness-watchdog idle threshold now operator-tunable via `tuning_sse_idle_threshold_seconds` (default... (#276) [Enhancement]
- pollOps SSE-up keep-alive cadence now operator-tunable via `tuning_pollops_sse_keepalive_seconds` (default... (#277) [Enhancement]
- SSE freshness watchdog false-flip fixed (#294) [Bug]
- Debounced `host:history_appended` SSE handler (#494) [Enhancement]
- `X-OmniGrid-Client-Id` request-correlation header for SSE self-filter (#498) [Enhancement]

### SNMP

- SNMP host-stats provider (sixth in the family) (#361) [Enhancement]
- SNMP per-host enable checkbox persistence fixed (#363) [Enhancement]
- SNMP raw + normalized panels added to host-drawer "Show debug data" (#364) [Enhancement]
- Per-host "Enable SNMP for this host" checkbox flipped from default-on to OPT-IN (#365) [Enhancement]
- SNMP `tuning_snmp_probe_timeout_seconds` + `tuning_snmp_concurrency` are now actually consumed — operator... (#366) [Bug]
- SNMP tunables added to `SettingsIn` Pydantic model (#367) [Bug]
- SNMP per-host probe targeting hard-gated on alias OR `snmp_name` (#368) [Enhancement]
- SNMP `probe_snmp` `try/except asyncio.TimeoutError` now reachable (#369) [Enhancement]
- SNMP per-host cache TTL knobs separated from Webmin's (#370) [Enhancement]
- `_snmp_get` / `_snmp_walk` log exception type at WARNING + carve out cancellation (#376) [Bug]
- SNMP debug-panel raw payload expanded (#386) [Enhancement]
- Dedicated `tuning_snmp_unreachable_cooldown_seconds` knob (#389) [Enhancement]
- SNMP-aware `host_metrics_sampler` (#392) [Enhancement]
- UCD-SNMP-MIB OIDs (1.3.6.1.4.1.2021.x) for embedded Linux (#395) [Enhancement]
- SNMP walks no longer crash on pysnmp 7.x (#398) [Bug]
- APC UPS card in host drawer (#412) [Enhancement]
- Per-interface SNMP traffic chart in host drawer — oper-status dot, ↓rx · ↑tx mono span, stacked bar... (#415) [Enhancement]
- Hosts-page SNMP chip respects per-host opt-in flag (#422) [Enhancement]
- SNMP CPU/Load/Memory cards hidden when host also has Beszel or node-exporter (avoids redundant disagreeing... (#424) [Enhancement]
- SNMP chart cards upgraded to match Beszel/NE chart styling (420×120 viewBox, gridlines, legend strip +... (#425) [Enhancement]
- SNMP interface list capped at top 10 by traffic + per-host "Show {count} more" toggle (busy-by-traffic-desc... (#426) [Enhancement]
- SNMP Memory chart Y-axis no longer reads "0 B / 0 B / 0" while waiting on live probe — derives max from... (#429) [Bug]
- "No data from any enabled provider" banner lists SNMP + Ping (#430) [Enhancement]
- SNMP charts on freshly-enabled hosts show "Collecting first samples" hint (#432) [Enhancement]
- SNMP Memory chart unit alignment via `fmtBytesAt(value, refMax)` (#433) [Enhancement]
- SNMP uptime trend + reboot detection (#434) [Enhancement]
- SNMP total-throughput chart — cumulative ifHCInOctets / ifHCOutOctets sums persisted, in/out... (#438) [Enhancement]
- SNMP-only nodes no longer see the misleading "Time-series sourced from Beszel/NE" banner (#441) [Bug]
- Help-circle metric-source tooltip on every chart (Ping + SNMP CPU/Load/Memory/Throughput/Pages + per-port).... (#442) [Enhancement]
- Per-port SNMP throughput chart — new `host_snmp_iface_samples` table, sampler write per active... (#444) [Enhancement]
- SNMP Load chart legend zero-when-chart-non-zero — `snmpLoadLegendValue` falls back to `snmpStats(...).max` (#445) [Enhancement]
- SNMP Load chart renders as % of cores instead of raw load values — `snmpCoresFor` + `snmpLoadPctLive` helpers (#447) [Enhancement]
- Printer pages chart hidden on non-printer SNMP hosts (UPS / router false positives suppressed via... (#450) [Enhancement]
- SNMP freshness banner always renders in `--warning` orange (#452) [Enhancement]
- "Collecting data..." spinner pattern landed on EVERY chart card during warm-up — Beszel/NE side... (#468) [Enhancement]
- Dedicated SNMP sample interval — `tuning_snmp_sample_interval_seconds` (default 0 = inherit global) (#473) [Enhancement]
- SNMP throughput delta helpers emit `null` on out-of-bounds (counter wrap / reboot / gap) instead of... (#474) [Bug]
- Capped `/api/hosts/{id}/snmp/iface_history` SELECT with `LIMIT h * 60 * 64` (#484) [Enhancement]
- SNMP throughput / per-port throughput / per-port utilization charts render genuine null gaps as visual breaks... (#490) [Enhancement]
- Module-load INFO line in `logic/snmp.py` reports which pysnmp walk function the resolver picked... (#493) [Enhancement]
- Per-(provider, host) auto-pause + manual resume across EVERY provider (Beszel, Pulse, node-exporter, Webmin,... (#501) [Enhancement]
- SNMP charts now follow the drawer's 1h / 6h / 24h / 7d range picker (#504) [Bug]
- Time-range picker (1h / 6h / 24h / 7d) now renders on the host drawer for SNMP-only hosts (managed switches,... (#511) [Enhancement]
- Hardware card SNMP rows (model / serial / firmware) now render `—` placeholder when the snapshot saw the... (#512) [Bug]
- UPS info card now renders when ANY UPS field is present (live OR stale), not just `host_ups_status` (#518) [Bug]
- Per-port utilization chart now renders on hosts whose SNMP agent doesn't expose `ifHighSpeed` (printers /... (#520) [Enhancement]
- SNMP "Collecting first samples — chart will populate after the next sampler tick (~N min)" hint now reflects... (#526) [Enhancement]
- Printer info card now stays mounted with cached values when the SNMP provider is offline (#527) [Bug]

### Ping

- Added `icmplib==3.0.4` to `requirements.txt` so the Ping provider's "use ICMP" toggle becomes wired out of... (#296) [Enhancement]
- Ping-only hosts now register as "configured", get a provider chip, and surface accurate up/down status (#299) [Enhancement]
- Settings → Host stats TABS refactor shipped (#300) [Enhancement]
- Ping host-stats provider end-to-end (#301) [Enhancement]
- Settings → Host stats → Ping → Test target picker — fixed empty dropdown when the operator opens the Settings... (#302) [Bug]
- Hosts table — CPU / Memory / Disk bars no longer render on host ROWS for ping-only hosts (#303) [Bug]
- docker-compose.yml — added `cap_add: [NET_RAW]` to the `omnigrid` service so the Ping provider's optional... (#306) [Enhancement]
- Host-drawer Ping latency chart shipped (#308) [Enhancement]
- Drawer chart-grid wrapper now opens for `h.ping_enabled` too — pre-fix the gate was `(h.beszel_id ||... (#309) [Bug]
- Ping-only host CPU/Memory/Disk surfaces tightened across hosts table + drawer (#310) [Bug]
- /api/hosts/debug — `active_providers` now per-host filtered (#312) [Enhancement]
- Ping sampler hardening — robustness pass (#313) [Enhancement]
- Host drawer — dedicated Ping debug box (raw + normalized) added to the existing per-provider debug panel... (#314) [Enhancement]
- Settings → Host stats renamed to "Providers" — operator request that the section name reflect what it... (#315) [Enhancement]
- Ping chart range picker (1h / 6h / 24h / 7d) + cadence wiring complete (#317) [Enhancement]
- CURATED_FIELDS + CURATED_REFRESH_FIELDS extended for ping (#318) [Enhancement]
- Drawer second chart-grid wrapper now also opens for `h.ping_enabled` (#319) [Enhancement]
- Ping legend ms-formatting fix in host-drawer chart card (#320) [Bug]
- Ping chart x-axis labels were blank — fixed (#321) [Bug]
- Per-provider chip colour customisation in Settings → Providers (#326) [Enhancement]
- Hosts header provider-chip strip now includes ping (#328) [Bug]
- Host drawer Ping latency chart promoted to its own full-width row above CPU/Memory/Disk.. (#329) [Enhancement]
- Per-row provider chips on the Admin → Hosts EDITOR (the small `beszel`/`pulse`/`exporter`/`webmin`/`ping`... (#346) [Enhancement]
- Provider chips on the Hosts page header toolbar (top strip showing beszel/pulse/node_exporter/webmin/ping)... (#352) [Enhancement]
- SSH "Enable for this host" checkbox moved from RIGHT to LEFT of the SSH section, matching the Ping section's... (#355) [Enhancement]
- Ping port + transport per-host inputs now also disable when the host's main "enabled" is OFF — operator... (#379) [Enhancement]

### UPS / battery

- APC PowerNet-MIB OIDs (1.3.6.1.4.1.318.x) for Smart-UPS family (#394) [Enhancement]
- APC UPS card refinements in the host drawer (#515) [Enhancement]
- APC UPS over-time charts (Output Load %, Battery %, Battery Temperature) in the host drawer (#516) [Enhancement]

### Printer

- Printer-MIB walks added (#409) [Enhancement]
- Printer card supply bars now render in their mapped brand colour (cyan/magenta/yellow/black/waste-grey)... (#423) [Enhancement]
- Printer supply names render brand acronyms + SKU codes ALL CAPS — `titleCase()` rule extension (#436) [Enhancement]
- Printer pages-printed sparkline + lifetime headline (#439) [Enhancement]
- Lifetime page count repositioned inside Printer card body at 18px semibold mono (#449) [Enhancement]
- Printer card freshness banner — orange "Last sample Xm ago" via `snmpHistoryFreshness(h)` + snapshot-stale... (#467) [Bug]
- Printer card uses DB-backed history fast-path — `snmpLatestPageCount` walks history backwards (#469) [Enhancement]
- Pages printed chart REMOVED entirely per operator request (#470) [Enhancement]

### Beszel / Pulse / Webmin / Portainer

- Outer 45s timeout on `/api/hosts/one/{host_id}` to prevent NPM 504s (#241) [Enhancement]
- Mitigation — Beszel + Pulse hub probes inside `_do_host_provider_probe` now run in parallel via... (#259) [Enhancement]
- `_get_host_provider_state(force=True)` now also drops the per-host Webmin caches (#266) [Enhancement]
- Webmin probe outer budget unified across legacy `api_hosts` AND `_merge_one_host` via... (#274) [Enhancement]
- `_AUTH_COOLDOWN_SECONDS` duplicated across `logic/webmin.py:74` AND `logic/ssh.py:111` unified under one... (#280) [Enhancement]
- Move Webmin cache TTLs to Settings → Host stats → Webmin section (#285) [Enhancement]
- Settings → Host stats — unified Save (#289) [Enhancement]
- Admin Save button standardisation — in-flight + disabled state across Notifications / Portainer / OIDC + audit of ~10 other Save buttons + saveSchedule / saveRetention modal Saves + saveSshSettings label normalisation (#290) 
- Settings → Host stats tab labels simplified per operator request — three keys in `static/i18n/en.json`... (#298) [Enhancement]
- UI consistency — Apprise (Notifications) + SSH admin tabs now have an "Enabled" / "Disabled" pill next to the... (#338) [Enhancement]
- UX review batch — i18n hardcoded-string sweep, drawer/modal A11Y dialog roles, global focus-visible ring, prefers-reduced-motion expansion, skip-link utility, and /admin/hosts hard-href fix (#410) 
- Beszel + Pulse Test buttons pinned right via grid layout (`grid-cols-[1fr_auto]` + `justify-self-end`) (#414) [Enhancement]
- Hosts-toolbar Open Beszel / Open Pulse buttons floating to the trailing edge — three-pass fix landing on... (#440) [Bug]
- Beszel Load avg chart shows `load` unit chip in title (#455) [Enhancement]
- GPU chart cards (Power Draw / Usage / VRAM) for hosts with discrete GPUs via Beszel `stats.g` (#460) [Bug]
- Beszel Load avg chart renders as % of cores via `la*_pct` per-tick fields (#462) [Enhancement]
- README.md updated against current state — host telemetry charts list extended (Temperature, GPU Power / Usage... (#482) [Enhancement]
- Beszel history fetch now picks the right aggregation tier for the requested window (#513) [Bug]
- Pulse + Beszel probe failures now log to stdout (and therefore land in Admin → Logs) (#523) [Bug]
- Pulse and Beszel probes now hard-gate on explicit `pulse_name` / `beszel_name` aliases (#525) [Bug]

### Provider chips & icons

- Per-provider chip colours apply reactively in Hosts page + drawer (#327) [Enhancement]
- Provider icons (mono SVG) in Settings → Providers tab strip + Admin → Hosts collapsed-card chip strip —... (#362) [Enhancement]
- Hosts-page header provider chips became clickable filters (#391) [Enhancement]
- Provider tab strip dot now uses `.dot-on` / `.dot-off` utility classes (#407) [Enhancement]
- Per-port utilization heatmap. ifHighSpeed walk + `link_speed_mbps` persistence +... (#451) [Enhancement]
- `network_ifaces` added to `_BARE_SNAPSHOT_KEYS` so per-iface chip strip + per-port heatmap fall back to... (#476) [Enhancement]
- Per-iface 32-bit counter degraded badge on the host drawer's network-iface chip strip (#491) [Enhancement]
- "Last successful probe" timestamp on every provider chip (#497) [Enhancement]

### Drawer, charts & Node Exporter

- Admin → Process tunables — bounds rendered as three small icon chips (↓ min · ↑ max · ◎ default) instead of... (#248) [Enhancement]
- node-exporter per-host probe timeout unified across THREE consumers via... (#275) [Bug]
- Move "node-exporter probe timeout (seconds)" out of Process tunables to Settings → Host stats → Node-exporter... (#286) [Bug]
- Host drawer — dedicated "Enabled agents" card with colored pills, sitting just above the System card (#307) [Enhancement]
- Host drawer — dedicated "Enabled agents" card with colored pills + repositioned (#311) [Enhancement]
- History view's OP cell chip wraps `gather refresh` (and any multi-word op_type) onto two lines, looking... (#322) [Bug]
- Cloudflare brand icon shipped — `static/img/icons/cloudflare.svg` from homarr-labs/dashboard-icons (orange... (#324) [Enhancement]
- Tiny 9px package icon next to display name when sourced from asset inventory (operator-typed labels show no... (#357) [Enhancement]
- Stat-bar warn / crit thresholds operator-tunable (#406) [Enhancement]
- IDEA — Drawer focus-trap helper (`_focusTrap(el)`) (#417) [Enhancement]
- "+ Add URL" link in host drawer System card lands on the specific host's row in Admin → Hosts (#428) [Enhancement]
- Hardware inventory rows (host_model / host_serial / host_firmware) added to drawer Hardware card (#437) [Enhancement]
- Chart-source tooltip simplified — `metricSource()` returns only the active primary provider, no fallback... (#453) [Enhancement]
- Faded amber `⚠` triangle prefix on every stale text element via `.stale:not(.stat-bar)::before` (#454) [Bug]
- Permanently-flat chart cards hide after 1h soak via `hostChartIsPermanentlyFlat` (#456) [Enhancement]
- Chart title order unified `name → [unit] → tooltip`; dynamic unit chips via `unitForBytes()` (#458) [Enhancement]
- Network + Bandwidth chart-source tooltips simplified — `metricSource()` returns one active source (#459) [Enhancement]
- Temperature chart shows "Collecting data..." spinner during warm-up (#461) [Enhancement]
- Total throughput / per-port throughput legend + Y-axis share ONE unit family via `fmtBytesAt(v, max)` (#463) [Enhancement]
- "Edit" button added to host drawer header (admin-only) — close-drawer + openAdminTab('hosts') +... (#464) [Enhancement]
- Per-port throughput polylines now draw — rewrote as 10 fixed polylines indexed against... (#465) [Bug]
- Total Throughput chart static-rate headline (`↓ rx ↑ tx`) above chart line; per-port utilization heatmap... (#466) [Enhancement]
- Pages chart no longer stays in spinner forever for idle printers — gate dropped `snmpPagesPerDayMax > 0`... (#471) [Bug]
- Per-port utilization chart converted from chip-strip heatmap to a true LINE CHART (top-5 ifaces, Y-axis... (#472) [Enhancement]
- 32-bit ifInOctets wrap detection — `extract_interfaces` tags each iface row with `counter_width: 32 | 64` (#475) [Enhancement]
- "Updated Xs ago" freshness label suppressed on permanently-flat charts (#479) [Enhancement]
- Per-port throughput legend defensiveness — verified no fix needed (#480) [Bug]
- Compact stale display when ALL host_* fields are stale (#496) [Bug]
- Host-drawer charts on a unified time x-axis (#505) [Enhancement]
- Host-drawer pause-banner + Resume-button consistency pass (#506) [Enhancement]
- Top-of-drawer "{N} providers auto-paused" affordance (#509) [Enhancement]
- Disabled-host banner copy (#510) [Enhancement]
- Host-drawer debug panel now exposes per-host counters & state (#521) [Enhancement]
- Charts cropped from the right on initial drawer open (#524) [Enhancement]
- Body-scroll lock when any drawer is open (#530) [Bug]
- Time-range picker (1h / 6h / 24h / 7d) now disables its buttons while the underlying loaders are in flight,... (#531) [Enhancement]

### Hosts editor, Host groups & Hosts page

- Perf — short-TTL cache on `load_host_snapshots()` (default 5s, admin-tunable via... (#230) [Bug]
- Debounce on the Hosts-view filter input (#242) [Enhancement]
- Admin → Hosts collapsed-card layout fixes (#316) [Bug]
- Hosts page lazy-loaded probe fetch via IntersectionObserver (#331) [Enhancement]
- Hosts + Host_groups + Providers admin tabs aligned to the standardised pattern (#341) [Enhancement]
- SSH icon repositioned to RIGHT of the Admin → Hosts editor row header (was on the LEFT) (#345) [Enhancement]
- Per-host SSH flipped from opt-out (`ssh.disabled=true`) to opt-in (`ssh.enabled=true`) (#347) [Enhancement]
- Host display label now falls back to the asset-inventory's stored name when the operator has left the Admin →... (#350) [Enhancement]
- Admin → Hosts editor's collapsed row header — the small green/grey SSH-state dot replaced with an SSH... (#351) [Enhancement]
- Admin → Hosts editor's collapsed row header — when the operator clears the display label, the header now... (#358) [Bug]
- Host-level "enabled" checkbox now hard-gates every per-provider checkbox in Admin → Hosts editor — operator... (#371) [Enhancement]
- "Page X of Y" pagination labels in Admin → Hosts editor + Admin → Host Groups now use the existing... (#387) [Enhancement]
- Friendlier hosts_config save-side error messages (duplicate id / custom_number) (#431) [Bug]
- Orphan sweep on lifespan startup + per-provider orphan detection (#528) [Bug]

### Admin & Settings pages

- Ops poll cadence tunable — switched from milliseconds to seconds in the admin UI (#263) [Enhancement]
- Auth rate-limit policy now operator-tunable (#278) [Enhancement]
- `_WEBMIN_HOST_CACHE_TTL` (30s success) + `_WEBMIN_HOST_FAIL_CACHE_TTL` (5s failure) in... (#282) [Enhancement]
- `_HOST_PROVIDER_CACHE_TTL = 10.0` in `main.py:_get_host_provider_state` now operator-tunable via... (#283) [Enhancement]
- `_PROBE_CONCURRENCY = 8` in `logic/host_metrics_sampler.py` now operator-tunable via... (#284) [Enhancement]
- Settings → Host stats tab strip — horizontal scrolling preserved, vertical scrolling suppressed (#297) [Enhancement]

### Logs view & retention

- UI reorganization — moved two tunables out of the generic Process tunables form to their domain-specific... (#287) [Enhancement]

### Schedules & automation

- SnmpEngine module-level singleton (#382) [Bug]
- Warming-up banner reads configured sampler interval — three-pass fix landing on `snmpWarmingUpText()` helper... (#443) [Bug]

### Mobile / responsive UX

- `extract_storage` unit-normalisation heuristic for hrStorageType=RAM (#375) [Enhancement]
- Host mobile-card `.host-mobile-card-metric .name` font bumped 9.5px → 10.5px and letter-spacing 0.5px → 0.3px... (#405) [Bug]

### Topbar, login & branding

- Investigate "new version" blue topbar button not appearing (#227) [Bug]
- Single context-aware refresh button — replaced the topbar's icon-only refresh + the Hosts-toolbar "Refresh"... (#236) [Enhancement]
- Topbar refresh button restyled to match the previous Hosts-toolbar shape (#237) [Enhancement]
- Alpine `t` shadowing in the topbar nav — `<template x-for="t in navItems()">` declared the loop variable as... (#240) [Bug]
- Login error fix — disabled-user case now returns specific 403 "Account is disabled (#288) [Bug]
- Login UI — 403 detail now surfaced (#291) [Enhancement]
- Login UI — password field cleared on every failed login attempt (#292) [Bug]
- `get_credential_by_credential_id` SELECT in `logic/auth.py` now includes `rp_id` (#374) [Bug]
- Deploy workflow redirects `docker login` stderr to `/dev/null` (#385) [Enhancement]
- A11Y review LOW + NIT findings (#413) [Enhancement]

### Filters, badges & status pills

- Clickable `button.chip` chips meet `--touch-target-min` on phones (≤768px viewport) (#399) [Enhancement]
- IDEA — Provider filter chip "Solo" via Shift-click (#418) [Enhancement]
- IDEA — CHANGELOG "What's New" badge after deploy (#420) [Enhancement]

### Internationalisation & accessibility

- "Error: " prefix in host-debug error display now uses i18n via new `debug_panel.error_prefix` key — operator... (#388) [Bug]
- A11Y / IA broader retrofit (tablist roles, progressbar attrs, profile-modal avatar role) (#416) [Enhancement]
- i18n bundle JSON syntax fix (#500) [Bug]

### Database / migrations / data

- SHA-256 git migration — local working tree, push remote, runner-side checkout all converted from SHA-1 to... (#304) [Enhancement]
- Deploy migration to Dockerfile-based image build (Plan A — full image with static/ + node_modules/ baked) (#333) [Enhancement]
- Snapshot-first render in `/api/hosts/list` (#517) [Enhancement]
- Per-host probe path now writes to `host_snapshots` (#522) [Enhancement]

### API endpoints & backend helpers

- `api_hosts` docstring gained a deprecation note directing bearer-token scrapers to `/api/hosts/list` +... (#256) [Enhancement]

### Documentation

- Fix `CHANGELOG.md` release-page links on the public git host (#245) [Bug]
- Three stale references to `tuning_ops_poll_interval_ms` / `OPS_POLL_INTERVAL_MS` cleaned up in `README.md`,... (#253) [Bug]
- deploy.yml — replaced `actions/checkout@v4` with a manual SHA-256-compatible clone step (#305) [Bug]
- Hardened deploy.yml version-source resolution — code-complete (#334) [Enhancement]
- Extend deploy.yml to also push the built image to the container registry (#335) [Enhancement]
- Dockerfile OCI `image.source` label now carries a multi-line LABEL comment cross-referencing... (#383) [Enhancement]
- `_clean_host_snmp` now carries an explicit comment documenting that omission == disabled (#384) [Enhancement]

### Internal cleanup, refactor & bug sweeps

- Enhancements sweep — 17 enhancements shipped in one batch (3 of the original 20 — were already covered) (#231) [Enhancement]
- `_do_host_provider_probe(active:..., cache_key: tuple)` annotation corrected from `list` to `set[str]` (#254) [Enhancement]
- `loss_pct` format spec in `logic/ping_sampler.py` is now defensive — `(result.get('loss_pct') or 0):.0f` (#378) [Bug]
- `_ALLOWED_TRANSPORTS` (frozenset) and `_TRANSPORT_ORDER` (tuple) hoisted from per-credential loops to module... (#381) [Enhancement]
- `paused_at` SQL drift fixed — extended `_failure_state_for_host` SELECT + return dict to surface the column... (#477) [Enhancement]
- Defensive `.get("passkeys_allowed", True)` in `main.py` (two call sites) replaces the `[]` subscript on... (#486) [Enhancement]
- Cleaned unused `_default` destructure in `logic/schedules.py:_run_prune_logs` — switched to `_, _, _lo, _hi =... (#488) [Bug]
- Resume button defensive clear + visual prominence (#508) [Bug]

### Other improvements & fixes

- `prune_old_logs` cutoff math + filename-date parse now route through a new shared `_resolved_tz()` helper... (#219) [Enhancement]
- Legacy `/api/hosts` now calls `_shape_host_api_row(h, s, providers, any_provider_enabled=True)` per row... (#220) [Enhancement]
- `_validate_id_token._find_key` now rejects `kid is None` instead of silently picking `keys[0]` (#221) [Bug]
- `verify_authentication` now actually performs the sign-counter regression check the comment promised (#223) [Enhancement]
- `verify_registration` now whitelists client-supplied `transports` against the documented... (#224) [Bug]
- `/api/events` now caps each connection's wall-clock lifetime at `_SSE_MAX_LIFETIME_SECONDS = 6 * 3600` (6h,... (#225) [Enhancement]
- `auto_provision_authentik` username collision is now O(1) in expectation (#226) [Enhancement]
- Cursor:pointer fix — global `button { cursor: pointer; }` rule + `button:disabled { cursor: not-allowed }`... (#229) [Enhancement]
- Stale-data badges in the Hosts UI — three gaps closed end-to-end (#233) [Bug]
- Polling pill UX enhancement — pill mirrors the picker's chosen mode (Live / Off / Polling) with appropriate... (#235) [Enhancement]
- Loaders for Admin → Users / Sessions / Tokens (#238) [Enhancement]
- CSRF mismatch self-recovery in the global fetch wrapper (#239) [Bug]
- Fix fan-out 504s from `/api/hosts/one/<id>` saturating NPM's upstream pool (#244) [Enhancement]
- No-static-config rule + first knob converted (`PARALLEL` → `tuning_hosts_parallel_fetch`) (#246) [Enhancement]
- Admin → Process tunables — fixed hardcoded "six" subtitle + rewrote every help string with detailed use-case... (#247) [Bug]
- switched from relative paths to absolute git-host URLs (#250) [Bug]
- `_get_host_provider_state` re-computes `active` + `cred_blob` + `cache_key` INSIDE `_host_provider_lock` via... (#252) [Enhancement]
- `_webmin_host_cache.pop(h["id"], None)` also fires on failure-write branch (#255) [Bug]
- Fix — added `tuning_host_snapshots_cache_ttl_seconds` to the SPA's `tuningKeys` array (#258) [Enhancement]
- Version link references switched to ROOT-RELATIVE paths (#262) [Enhancement]
- Per-host probe wall-clock as hover-title on the host status dot (#264) [Enhancement]
- Removed env-var-name hint line from Admin → Process tunables rows (#265) [Enhancement]
- Prometheus histogram `omnigrid_host_provider_lock_wait_seconds` on `_host_provider_lock` acquire time (#268) [Enhancement]
- Request-correlation log line at every `events.publish` site (#270) [Enhancement]
- Hosts header label fixed — "polling off in Live" UX bug (#271) [Bug]
- Convention-violations housekeeping notes — closing for record (no work to ship) (#279) [Bug]
- Sorted Process tunables form alphabetically by translated label (#281) [Enhancement]
- Nodes-section source-count chip overcount — fixed both sides (#323) [Enhancement]
- Split `cloudflared` from `cloudflare` "solved now" (#325) [Bug]
- Three-front fix shipped (#332) [Bug]
- Flip Swarm to PULL from the container registry instead of using local-only tags (#336) [Enhancement]
- Removed Admin → Version page + GET/POST `/api/admin/version` endpoints (#337) [Bug]
- Title-row spacing unified across ALL admin tabs to the dominant `mb-2` pattern (#339) [Bug]
- Admin → Sessions tab spacing unified — `space-y-3` → `space-y-4` (matches Users / Tokens / Notifications... (#340) [Enhancement]
- Automated dep-bump PR config added for the public mirror (#343) [Enhancement]
- Fixed the digest-mismatch ✕ status on OmniGrid's own row (#344) [Bug]
- CRITICAL: cross-host SSH toggle bug — ticking row A's checkbox auto-enabled OTHER rows that didn't have an... (#348) [Enhancement]
- Digest-mismatch root cause + real fix (#344 follow-up; #117 investigation result) (#349) [Bug]
- Provider chips on the Hosts header toolbar now use `class="chip"` instead of `class="pill"` so the... (#353) [Bug]
- Long display labels now ellipsis-truncate with `min-w-0 max-w-[280px] truncate` instead of pushing the SSH... (#354) [Enhancement]
- SSH icon (and any other binding that reads from row data) was returning STALE state until a hard refresh... (#356) [Bug]
- Legacy `/api/hosts` refactored to compose `_get_host_provider_state` + `_merge_one_host` — operator... (#360) [Enhancement]
- Lazy IO observer fan-out now honours `tuning_hosts_parallel_fetch` concurrency cap (#372) [Enhancement]
- Renamed `for c in creds:` → `for cred in creds:` in `api_local_login_webauthn_start` (#377) [Enhancement]
- Host icon resolution now reads `assetForHost(h).name` / `type_short` / `vendor` / `model` as additional... (#380) [Bug]
- `probe_snmp` reads ENTITY-MIB physical-entry walks + sysContact / sysLocation (#390) [Enhancement]
- `probe_snmp` extended with Dell DELL-RAC-MIB (iDRAC) + Cisco CISCO-MEMORY-POOL-MIB / CISCO-PROCESS-MIB /... (#393) [Enhancement]
- SYNOLOGY-MIB OIDs (1.3.6.1.4.1.6574.x) for DSM-based NAS (#396) [Enhancement]
- Ubiquiti UniFi switch / AP sysDescr "MODEL, FIRMWARE" parser (#397) [Enhancement]
- `var(--provider-icon-size, 14px)` fallback literal removed from `.provider-icon` (#400) [Enhancement]
- `rgba(0, 0, 0, 0.18)` literal on `.log-sev-pill.is-active .log-sev-count` replaced with new... (#401) [Enhancement]
- `--r-pill: 999px` token added; all 7 `border-radius: 999px` literals migrated to `var(--r-pill)` — operator... (#402) [Enhancement]
- Typography token family declared on `:root` — `--fs-xs` (11px) / `--fs-sm` (12px) / `--fs-md` (13px) /... (#403) [Enhancement]
- Profile-modal avatar moved from inline `:style="'background: hsl(...)'"` to sanctioned `--avatar-hue`... (#404) [Enhancement]
- SweetAlert2 overrides token-ised — `13px` → `var(--fs-md)`, `12px` → `var(--fs-sm)`, `8px 18px` → `var(--s-3)... (#408) [Enhancement]
- Network card "idle interfaces" toggle for switches (#411) [Enhancement]
- IDEA — Density toggle (compact/comfortable/spacious) (#419) [Enhancement]
- Hosts-page CPU/Mem/Disk percentages now render as integers (`Math.round`) instead of `73.84579584587%` (#421) [Enhancement]
- Single-interface unhide — host with exactly 1 docker/internal iface (and no busy / idle ifaces) now renders... (#427) [Enhancement]
- Desktop Hosts-page CPU / Memory / Disk bars self-identify on hover via `:title` tooltips (#435) [Enhancement]
- No-data banner lists per-host enabled providers (was global `host_stats_source` CSV) —... (#446) [Enhancement]
- Per-field stale styling sharpened (opacity 0.55→0.45, saturate(0.6), dashed underline) (#448) [Bug]
- Per-port heatmap renders chips from live `network_ifaces[]` before iface_history accumulates (#457) [Enhancement]
- Dead `SettingsIn.show_header_clock` / `show_header_weather` fields removed (declared but never... (#478) [Enhancement]
- Provider icons + text labels in chips visually centered (#481) [Enhancement]
- Added `network_ifaces` to SPA `CURATED_REFRESH_FIELDS` (#483) [Bug]
- Unified host-refresh worker pool (#485) [Bug]
- Removed the legacy `_HOST_SNAPSHOT_KEYS` tuple in `logic/gather.py` (#487) [Enhancement]
- `_snmp_walk` connection-level errors now return whatever varBinds were already collected instead of... (#489) [Enhancement]
- Settings GET version int for cheap cross-tab change detection (#495) [Enhancement]
- Node column removed from the Stacks view (#499) [Enhancement]
- Resume-all button counted disabled providers (#502) [Enhancement]
- Per-provider admin-panel tuning-knob blocks share a centralised key list + disabled-gate helper (#503) [Enhancement]
- Services view's Node column now renders topology-style pills (host name + state-coloured dot, green for... (#507) [Enhancement]
- Stale banner now lists the actual stale field names so operators can identify what's counted as cached (#514) [Bug]
- host_swap_used now renders inline in the Hardware card (#519) [Bug]
- "Counters & state" debug-panel section moved to the FIRST position in the host-debug grid (#529) [Bug]
- Snapshot persistence timestamp (`_stale_ts`) now reflects "last LIVE probe" instead of "last save" (#532) [Enhancement]
- "No data from any enabled provider — OmniGrid could not match this host to <providers>" banner now suppresses... (#533) [Enhancement]

## [1.2.0] — 2026-04-28

Second MINOR cut on top of `1.1.0` — rolls up **118 closed issues** under the 1.2.0 milestone. Every entry shipped to the live deploy as a PATCH bump on the daily CI cadence; this MINOR bundles them under a single tag for rollback / changelog purposes.

### Highlights

- **FIDO2 passkeys as a 2FA factor** alongside TOTP — full enrolment flow, recovery codes, force-2FA toggle from Admin → Users, passkey transports rendered as inline chips.
- **OIDC / SSO end-to-end** — Google + Authentik + generic providers; secure cookie cleanup on every callback path; digest-mismatch + RP-ID hardening on macOS WebAuthn.
- **Real-time event stream** replacing the SPA's polling loops — new `/api/events` SSE endpoint backed by an in-process pub/sub bus; toolbar "Live" pill flips state on connection health; `op:created` / `op:updated` / `cache:invalidated` / `stats:refreshed` / `host:row_updated` and ~10 more events wired through.
- **Logs view + daily-rotated retention** — multi-level filter chips, copy-to-clipboard, configurable retention via Admin → Config, on-disk rotation honors level config at runtime.
- **Beszel / Pulse / Webmin / Portainer provider system** — per-provider chips, mono SVG icons, paused-banner state, drawer overlay surface, master enable toggles per provider.
- **Mobile / responsive overhaul** — no more horizontal page scroll on iPhone, mobile-first toolbars, Toolbar + Nodes header wrap cleanly, mobile topbar phase 1.
- **Notifications system** — 12+ event types wired through Apprise, per-event enable toggles in Admin, dedupe window, force-immediate test button.
- **Schedules & automation** maturity — schedule history view, master schedule enable, per-schedule run history.

### Authentication, passkeys & 2FA

- User force-2FA toggle from Admin → Users table (#114) [Bug]
- Enrolment QR was rendering at full container width (~600-800px on desktop). qrcode-generator SVG has no int... (#115) [Enhancement]
- FIDO2 passkeys as a 2FA factor alongside TOTP (#116) [Enhancement]
- QR rendering bug — TOTP enrolment QR was showing the raw `otpauth://...` URI instead of an actual QR code (#117) [Enhancement]
- The TOTP / 2FA policy section (master toggle + per-role required + lockout window) moves out of Admin → Con... (#119) [Enhancement]
- Button + dirty indicator on Admin → Authentication tab TOTP/2FA section (#121) [Enhancement]
- Profile section icons — About card heading gets `#icon-id-card`; Two-factor card heading swapped its inline... (#128) [Enhancement]
- Six text buttons (`→ readonly` / `Disable` / `Reset pw` / `Disable 2FA` / `Force 2FA` / `Delete`) replaced... (#133) [Enhancement]
- Users table status pills (Active / Disabled / admin / readonly / 2FA On / Off / Required) were rendering co... (#156) [Enhancement]
- Master toggle for passkey enrolment + login (`passkeys_allowed`, default true) (#158) [Enhancement]
- Wraps Duo's `webauthn>=2.0` package via `logic/webauthn_helper.py`; routes `GET /api/me/webauthn`, `POST /a... (#160) [Enhancement]
- Enrolment didn't reliably surface the password-manager save sheet (1Password / Bitwarden / iCloud Keychain) (#161) [Bug]
- Enrolment was failing with `SecurityError` behind NPM. `_request_rp_id` was reading `request.url.hostname`... (#162) [Enhancement]
- Profile → Passkeys card: "Add a passkey" button sat flush against the bottom of the enrolled-keys list with... (#164) [Enhancement]
- Sessions table now shows the 2FA method each session was authenticated with (Password / Password + TOTP / P... (#165) [Enhancement]
- `passkeys_allowed` now returned by `api_get_settings` next to the TOTP-policy fields (#196) [Enhancement]
- 17-enhancement sweep across OIDC / events / metrics / TOTP / Webmin / WebAuthn (#199) [Enhancement]
- Passkey transports rendered as inline chips (#213) [Enhancement]

### OIDC / SSO

- Style mono icons for Admin → Portainer + Admin → OIDC (Authentik) (#150) [Enhancement]
- `/api/oidc/test` now respects the in-flight `verify_tls` checkbox from the OIDC settings form instead of al... (#176) [Bug]
- `_validate_id_token` in `logic/oidc.py` was feeding the unverified id_token header's `alg` straight into Py... (#178) [Bug]
- `_validate_id_token` in `logic/oidc.py` now logs `[oidc] kid=... not in cached jwks (#185) [Enhancement]
- `_validate_id_token._find_key` now rejects `kid is None` instead of silently picking `keys[0]` (#200) [Bug]
- OIDC flow cookie now deleted on every callback failure path via `HTTPException(headers=...)` (#201) [Bug]
- `verify_authentication` now actually performs the sign-counter regression guard the docstring promised (#202) [Bug]

### Real-time / event stream

- SSE pill gains a third "reconnecting" state with amber pulse (#211) [Enhancement]
- Time event stream replacing the SPA's polling loops (#214) [Enhancement]

### Logs view & retention

- Logs view gained a severity multi-select filter (Error / Warning / Success / Info) (#146) [Enhancement]
- Logs on disk + configurable retention (#152) [Enhancement]
- Tab Admin → Logs viewer + new `prune_logs` scheduler kind (#153) [Enhancement]
- Logs → Files tab now renders log files with the same colourisation as the Live tab (#154) [Enhancement]
- `_run_prune_logs` schedule kind in `logic/schedules.py` accepted an admin-supplied `params.days` without a... (#179) [Enhancement]
- `_run_prune_logs` schedule history rows now record the resolved `days` value in `target_name` (`"42 log fil... (#188) [Enhancement]
- `prune_old_logs` cutoff math + filename-date parse now route through a shared `_resolved_tz()` helper s (#195) [Bug]

### Schedules & automation

- `/api/ops` poll cadence is now a tunable (Admin → Config → "Ops poll cadence (ms)"). Backed by `tuning_ops_... (#145) [Enhancement]
- Schedules ("Prune <docker-host>", "Refresh fleet cache") were re-seeding on every container boot even afte... (#159) [Enhancement]
- Rows could get stuck "running" forever after a lifespan cancel mid-run. `fire_schedule()` records `(last_op... (#175) [Bug]
- **Unified topbar refresh cadence** (#206). Replaced the separate SYNC + STATS pickers with ONE control offe... (#206) [Enhancement]

### Notifications

- Notifications admin tab into Notifications + General; per-event notification toggles. `logic/ops.py:notify(... (#107) [Enhancement]
- Notification (#108) [Enhancement]
- When a notification fires for a specific user (per-event opt-in path with `actor_username`), the configured... (#138) [Enhancement]
- Host_paused" notification event fires when `host_metrics_sampler` auto-pauses a host after the configured f... (#142) [Enhancement]
- Success notification title now includes the new version number (#143) [Enhancement]
- `notify(event=...)` was hardcoding the per-event admin-gate default to `True`, but `_NOTIFY_EVENT_DEFAULTS`... (#169) [Enhancement]

### Hosts editor & Host groups

- Subgroup in Admin → Host Groups now scrolls the new row into view + focuses the name input (#113) [Enhancement]
- View: parent group labels now render in `--text-dim` (slightly faded) so sub-group labels stand out as the... (#197) [Enhancement]
- Stale-data badges in the Hosts UI (#216) [Enhancement]

### Drawer, charts & Node Exporter

- `loadHostHistory` now stamps `loadedAt = Date.now()` on every successful HTTP 2xx, regardless of whethe (#100) [Enhancement]
- Chart "?" data-source icons in host drawer (#129) [Enhancement]
- Chart `?` icons now resolve a definitive per-host label instead of a generic "Beszel OR node-exporter" string (#130) [Enhancement]
- Host metric-source tooltip now correctly resolves `cpu` and `load_avg` to node-exporter for NE-only hosts (... (#137) [Bug]
- Tooltip cropped at the host-drawer start edge on left-column metric cards (#141) [Bug]
- Chart in the host drawer for hosts whose Beszel agent emits thermal sensors (e.g (#166) [Enhancement]
- Chart upgraded to multi-line + Y-axis scale (#167) [Enhancement]
- Chart polylines were invisible AND y-axis labels rendered out of bounds (#172) [Enhancement]
- `refreshHostRow` in the SPA leaked stale fields when `/api/hosts/one/{id}` omitted a key (#177). The origin... (#177) [Bug]
- Card legend chips overflowed the chart's right edge on hosts with many thermal sensors (8 cores) (#182) [Enhancement]
- Host cards reported memory as 1024× the real value on Webmin module variants whose `mem_total` / `memory_to... (#190) [Bug]
- Host drawer "Updated Xs ago" label gains absolute-ISO tooltip for Grafana correlation (#212) [Enhancement]

### Stats sampler & metrics infra

- `host_net_sampler` was ignoring the permanent-fail auto-pause. The metrics sampler already skipped paused h... (#151) [Bug]
- `stats_samples` was gaining duplicate rows for the most-recent sample of each item after every container re... (#168) [Enhancement]
- `_HOST_SNAPSHOT_KEYS` whitelist in `logic/gather.py` was dropping real provider-emitted fields, so when a p... (#170) [Bug]
- `_record_failure` in `logic/host_metrics_sampler.py` was sync but reached for `asyncio.get_event_loop()` to... (#180) [Enhancement]
- `resumeHostSampling` force-refreshes immediately after the operator un-pauses a host so the first post- (#181) [Enhancement]
- `_get_host_provider_state` cache key in `main.py` now includes the active-sources tuple. Previously a setti... (#183) [Enhancement]
- `_get_failure_state` (`logic/host_metrics_sampler.py`) docstring cleaned up (#189) [Enhancement]
- Host-snapshots read-side cache (#192) [Bug]
- `_get_failure_state` in `logic/host_metrics_sampler.py` lagged the schema after #189 added `host_failure_st... (#193) [Enhancement]
- _warned_no_mounts` set replaced with a 1024-entry FIFO-evicting `OrderedDict` (#205) [Enhancement]
- StaleAge guard for missing `_stale_ts` (#207) [Enhancement]

### Beszel / Pulse / Webmin / Portainer

- `_flatten_temperatures` was being called THREE times per point in `logic/beszel.py:fetch_system_history` (o... (#184) [Enhancement]
- Fetch_system_history` in `logic/beszel.py` was building the PocketBase filter via f-string interpolation (#191) [Bug]

### Admin & Settings pages

- Admin env-vars-still-set warning banner (#104) [Enhancement]
- Admin → Version copy + the deploy.yml bump-step note. `patch_label` drops the "(CI-managed)" suffix; `patch... (#105) [Enhancement]
- Two-layer scoping (admin global + per-user) (#110) [Enhancement]
- Becomes a settings-sidebar peer of Profile / Ignore list / Language. `settingsSections` gets `{id:'notifica... (#118) [Enhancement]
- Settings-sidebar peer of Profile / Notifications / Ignore list / Language (#120) [Enhancement]
- Save-button copy across admin tabs (#123) [Enhancement]
- Header icons on Admin + Settings views (#124) [Enhancement]
- Intro paragraph ("User accounts, active sessions, and API tokens (#127) [Enhancement]
- Every admin tab's primary heading now renders its matching `adminSections[i].icon` next to the title using... (#131) [Enhancement]
- Users / Sessions / Tokens intro paragraph moved from above the section boxes to below them, so the start of... (#147) [Enhancement]
- Log (Admin → History) now uses server-side paging instead of fetching the whole filtered set up to a 500-ro... (#173) [Enhancement]
- Admin → Config tuning fields client-side integer + bounds validation (#210) [Enhancement]

### Topbar, login & branding

- Topbar widgets card always showed "Unsaved" indicator on page open. `_headerPrefsBaseline` was initialised... (#112) [Bug]
- Logo inside the source chip on the Profile page (#125) [Enhancement]
- Schedules (Scheduled + Queue), and Create-User / Create-Token card headers now carry matching icons consist... (#136) [Enhancement]
- Reload" banner was appending `_v=` to the URL on every click instead of replacing it (URL grew as `?_v=1.1.... (#149) [Enhancement]
- Assertion verifier rejected with "Unexpected client data origin" when NPM rewrites the `Host` header to its... (#163) [Enhancement]
- Every hardcoded English string flagged on the SPA + login page now flows through `t('key.path')` (#174) [Enhancement]

### Vendor icons

- Three returns in `iconUrlFor` plus `hostIconUrl`'s explicit-override path AND keyword-scan path (stack/item... (#215) [Bug]

### Filters, badges & status pills

- Symbol>` dedup on `static/index.html`. 15 unique icons (copy / chevron-right / chevron-down / chevron-up /... (#111) [Enhancement]
- "Unsaved" pill text now flashes subtly on a 2s opacity cycle (1 → 0.55 → 1, ease-in-out) (#122) [Enhancement]
- Both flipped from `pill-success` (bright green) to `pill-ok` (subtle muted-green) (#134) [Enhancement]
- Fail marker for chronically-down hosts (#135) [Enhancement]
- `is_meaningful(False)` returned False because Python's `bool ⊂ int` made `isinstance(False, int)` true and... (#194) [Bug]
- Updates badge on the Stacks nav button (#217) [Enhancement]

### Mobile / responsive UX

- Pinch-zoom is now actually disabled on iOS Safari, not just on Android. iOS Safari deliberately ignores the... (#132) [Enhancement]

### API endpoints & backend helpers

- `/api/hosts/one/{host_id}` now accepts `?force=true` to bypass the 10s provider-state cache, mirroring the... (#101) [Enhancement]
- Test endpoints surface human-readable failure summaries instead of raw upstream stack traces (#103) [Enhancement]
- Version page now edits every component (MAJOR / MINOR / PATCH) and writes the values straight to `VERSION.txt` (#106) [Enhancement]
- Timezone fallback now surfaces in `/api/me`'s `client_config.scheduler_tz` (`{configured, resolved, fallbac... (#186) [Enhancement]
- Passkeys_allowed in api_get_settings (#198) [Enhancement]

### Documentation

- Documentation refresh pass — 5 docs files modified to match the recently-shipped feature waves: PII leak in... (#126) [Bug]

### Internal cleanup, refactor & bug sweeps

- Field error on a filtered-out row no longer silently no-ops. `focusFirstFieldError` in `static/js/app.js` e... (#102) [Bug]
- Startup robustness pass. (a): `seed_stats_cache_from_db` and `seed_nodes_info_from_snapshots` moved into a... (#140) [Bug]
- Tab primary action buttons unified (#157) [Enhancement]
- Dead-code cleanup from (#171) [Bug]
- `_HOST_SNAPSHOT_KEYS` is no longer a hand-maintained tuple drift class. Replaced with an `_is_snapshot_key(... (#187) [Enhancement]
- 10-bug sweep shipped in one batch (#203) [Enhancement]
- Five UX-bugs and five UX-enhancements shipped together (#207–#215). was already fixed via #198 (passkeys_al... (#208) [Enhancement]

### Other improvements & fixes

- Editor: typing `custom_number` into a row + tabbing out no longer reorders the row mid-edit. cn `@input` no... (#109) [Enhancement]
- `host_permanent_fail_window_seconds` was kept as a SettingsIn field, GET-side resolver row, and POST-side v... (#139) [Enhancement]
- Dot flicker on the Hosts view's 15s poll cycle (#144) [Enhancement]
- Notifications event grid: "Host sampling auto-paused" split out of the Security events group into its own "... (#148) [Enhancement]
- Edit modal: `kind` + `cadence_mode` dropdowns weren't preselecting the saved value (the documented Alpine s... (#155) [Bug]
- Pointer on every clickable button (#204) [Enhancement]
- SSH terminal close-code toasts (4400/4401/4402/4403) with origin-mismatch path showing NPM-debug guidance (#209) [Enhancement]

## [1.1.0] — 2026-04-26

First MINOR cut after the `1.0.0` baseline — rolls up **97 closed issues** under the 1.1.0 milestone. Every entry shipped to the live deploy as a PATCH bump on the daily CI cadence; this MINOR bundles them under a single tag for rollback / changelog purposes.

### Highlights

- **Drawer-based host UX**: row-expansion converted to a slide-out drawer with explicit 12-col grid + slide animation; host details, debug panel and SSH-run toggles all live in the new drawer surface.
- **Host historical charts from node-exporter** — Prometheus/Grafana-lite path for NE-only hosts. New chart card grid: CPU/Memory/Disk + Bandwidth + Disk I/O + Load Average (1m/5m/15m).
- **Live xterm.js SSH terminal** in Admin → Hosts (admin-only WSS to a backend asyncssh PTY).
- **Asset API integration** on host rows — model/serial/location autofill button + dirty-state tracking.
- **Schedules infrastructure** — daily / weekly / monthly schedules now actually fire (grace window added).
- **Vendor icons batch** — ~30 new vendor icons (Aqara, ASUS, Alienware, Amazon Fire TV, Bose, Chromecast, HDHomeRun, Humax, J-Tech Digital, Kaonmedia, Nixplay, Samsung family rationalisation, +14-icon brand batch).
- **Admin master toggles** for Apprise / Open-Meteo / Portainer / SSH; child controls disable when the master is off; unified Save + dirty-pill pattern across every Admin tab.
- **Multi-database scaffolding** (laying the groundwork for non-SQLite backends).
- **i18n infrastructure** — `actions.close` and friends, every shipped string now flows through `t()`.

### Hosts editor & Host groups

- Host rows joined against an external asset API for model / serial / location, with autofill button + dirty-... (#3)
- Toggle for host-drawer Debug data panel (#4)
- The first character into a host row's ID collapses the panel (#8)
- Range pre-fill on +Add host group (#11)
- "Collapse all" button visual fix (#14)
- "+ Add sub-group" quick button on parent host groups (#15)
- `+ Add sub-group` parent dropdown didn't reflect the chosen parent (#19)
- Group range error message wasn't showing (#23)
- `Show children` parent dropdown adjustment + Expand all / Collapse all bulk buttons (#27)
- Host drawer polish — explicit 12-col grid with `col-span-6` cards, slide animation switched from Alpine x-t... (#34)
- Hosts count badge on the "Hide hosts without agents" filter (#40)
- Groups + sub-groups now HIDDEN when "Hide hosts without agents" filter is on (preference reversed from #45) (#45)
- Service summary in HOST DRAWER (#64)
- Range filter on host drawer charts now triggers refetch (#66)
- Usage chart in host drawer (Beszel) (#68)
- For the Admin → Hosts editor (122 hosts → 200+ projected) (#72)
- Hosts editor page across reloads / tab nav (#79)
- Only host drawer: Disk I/O + Network charts now distinguish "no activity in window" from "node-exporter doe... (#85)
- Pagination + sticky action bar mirroring the Hosts editor (#86)
- Debug + SSH-run toggles in the host drawer now scroll the just-expanded body to the top of the drawer viewport (#96)
- Hosts / Host groups action bar now matches the editor section's width AND pins correctly to the viewport bo... (#97)

### Drawer, charts & Node Exporter

- View: CPU sparkline invisible on idle nodes (#21)
- Row expansion converted to slide-out drawer (#22)
- Sparks self-diagnostic + `app().statsDebug()` console helper (#35)
- Host historical graphs from node-exporter (Prometheus/Grafana-lite path for NE-only hosts) (#41)
- Mem/Disk chart Alpine errors fixed (SVG <template> doesn't work) (#47)
- Subtitle reflects actual stats picker + polling cadence honors it (#52)
- In + Net Out combined into one chart shipped (#61)
- Disk I/O chart shipped (#62)
- Average chart shipped (1m / 5m / 15m) (#63)
- Bandwidth chart shipped (#65)
- Line chart legend values no longer all-red (#67)
- Theme + hotkeys pushed down by stats picker (#73)
- I/O chart hidden for NE-only hosts (#77)
- Only host Disk I/O chart now populates from `node_disk_{read,written}_bytes_total` counters (#78)
- Drawer "No NIC activity" hint now branches on whether node-exporter is in play, not on whether Beszel is ma... (#80)
- Only host Disk I/O chart was stuck on perpetual `0 B/s` for NAS / RAID boxes (Synology, TrueNAS, OPNsense).... (#82)
- Disk I/O support for NE-only hosts (#89). `parse_disk_counters` now falls back to `node_devstat_bytes_tota... (#89)
- Drawer charts now show a subtle `Updated Xs/m/h ago` freshness hint beside the time-range picker (#95)

### Admin pages: Apprise / Open-Meteo / Portainer / SSH / Debug / Sessions

- Admin-only xterm.js viewport over WSS to a backend asyncssh PTY (#2)
- Debug-panel toggle removed from Admin → Hosts (#10)
- Service "enabled" master switches for Apprise, Open-Meteo, Portainer, SSH (#13)
- Admin → all tabs — master-toggle treatment unified: child controls disable when the master is off; Apprise... (#18)
- Admin tabs use Save button + show "Unsaved" indicator (Apprise / Open-Meteo / Portainer / SSH) (#20)
- Api/items` 500 scope bug (#37)
- Inventory dirty pill unified with other admin tabs (#49)
- 4 admin-tab dirty flags unified to smart-getter pattern (#50)
- Meteo Save button moved below the URL input (#51)
- Admin → Config tab — UI override for the 6 process-level tunables (#76)
- Admin → Debug tab: smart-getter dirty pattern + Save button (#81)
- _format_provider_test_summary()` in `main.py` keeps the Pulse + Beszel test-connection response shape ident... (#91)

### Schedules

- Daily / weekly / monthly schedules now actually fire (grace window added (#16)
- weekly npm audit + node_modules served via allowlist (was wildcard mount) (#55)

### Topbar, login & branding

- Topbar split into two rows (Option A) (#7)
- Clock + weather repositioned LEFT of the user avatar (#9)
- Brand icons batch — 14 new icons + keyword wiring (#32)
- Humax brand icon added (#42)
- Clean wordmark for `samsung`, corporate mark to `samsung-electronics` (#43)
- Kaonmedia brand icon added (#44)
- Header "Update stack" button hides when stack is expanded (#46)
- Mobile topbar phase 1 — no more horizontal page scroll on iPhone (#56)
- Toolbar + Nodes header wrap cleanly on mobile (#57)
- Topbar widgets prefs follow the dirty-pattern (no auto-save on toggle) (#59)
- Avatar lifts up to row 1, clock+weather take their own row (#60)
- Utility belt merged into header flow + language above SYNC (#70)
- Page logo no longer shows a white halo at the rounded corners (#93). `static/login.html` swapped from the... (#93)

### Vendor icons

- ~30 new vendor icons added across multiple batches (Aqara, ASUS, Alienware, Amazon Fire TV, Bose, Chromecas... (#6)
- HDHomeRun + J-Tech Digital + Nixplay (#71)

### Documentation

- `CHANGELOG.md` (this file) at the repo root, in Keep-a-Changelog format, with `[Unreleased]` + `[1.0.0]` ba... (#88)
- `README.md` ref updated from `notes/note_authentik.txt` to `notes/guidelines/authentik.md` (#92)
- Operator-private hostnames in shipped docs and code comments with example.com placeholders (#94)

### Filters, badges & status pills

- Paused"` status now correctly maps to `"down"` (#38)
- Colour cleanly + always show "0 failed" (#74)
- Filter bar (Stacks / Services / Nodes views): the divider between the health and status filter groups no lo... (#84)

### Internationalisation & translations

- `actions.close` i18n key (#29)

### Database / migrations / data

- Type ShortName field name confirmed + backend exposes `type_short` (#26)
- schema-migration infrastructure (logic/migrations.py) (#54)
- User UI prefs sync (cross-device) (#58)
- Scaffolding for multi-database support (#75)

### Internal / refactor / code review

- Host Groups editor — collapsible children, NUMBER input moved to the natural Tab-order column, group headin... (#5)
- Signature-based dedupe (#12)
- Short detection widened + diagnostic added (#17)
- Reverts/cleanup follow-ups from this session (#24)
- Fix turn from the code-review report (#31)
- **Code-review compliance batches** (closed all of (#33)
- surface SESSION_SECRET-auto-generated warning to admins (#53)
- Fresh full-code-review pass (#83)
- Model switched back to SemVer `MAJOR.MINOR.PATCH` after a brief stint with the `MAJOR.MINOR`-only model (#87)

### Other improvements & fixes

- `hostStatsSourceEnabled()` field name typo (#1)
- Provider outages no longer blank the page (#25)
- The `_deriveTypeShort` JS acronym fallback (#28)
- Block agent-memory paths under `static/` (#30)
- Text-compaction fix (img_3.png) (#36)
- Filter Docker / k8s / Proxmox internal interfaces behind a toggle (#39)
- Password field is not contained in a form" warning silenced (#48)
- Paginate + add per-system match diagnostic (#69)
- _load_curated_hosts` between the two NE samplers (#90)

## [1.0.0] — 2026-03-21

Baseline release — first version under the SemVer + `CHANGELOG.md`
cadence (see `docs/RELEASE_PROCESS.md`). The changelog story starts
here.

<!-- Version link references — point to in-tree release-notes files.
     Each `docs/releases/_v<MAJORMINORPATCH>_release_notes.md` is the
     frozen per-MINOR release notes companion (operator-facing,
     vendor-neutral). Pointing the markdown link references at these
     in-tree paths means BOTH the IDE's static link checker AND the
     git-host's markdown renderer resolve the targets correctly, with
     no operator-private hostname / URL leaked. `[Unreleased]` points
     at `docs/RELEASE_PROCESS.md` — the operator runbook for cutting
     the next release. `[1.0.0]` has no entry because v1.0.0 is the
     baseline release with no companion notes file. -->

<!-- The link-ref block below uses blank-line separators between each
     definition (one definition per visual paragraph) as a deliberate
     stylistic choice — it reads more cleanly in a long file. The
     JetBrains markdown formatter would consolidate them into one
     contiguous block (no blank lines between), triggering the
     `IncorrectFormatting` weak-warning on every flagged line. The
     suppress pragma below scopes the noinspection to just this
     block — not a blanket file-wide suppression. -->
<!--suppress IncorrectFormatting -->

[Unreleased]: docs/RELEASE_PROCESS.md

[1.1.0]: docs/releases/_v110_release_notes.md

[1.2.0]: docs/releases/_v120_release_notes.md

[1.3.0]: docs/releases/_v130_release_notes.md

[1.4.0]: docs/releases/_v140_release_notes.md

[1.5.0]: docs/releases/_v150_release_notes.md

[1.6.0]: docs/releases/_v160_release_notes.md
