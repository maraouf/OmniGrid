# Queue
Trimmed 2026-12-24: finished items removed — they are in git history (`git log -p -- QUEUE.md`, last full copy at `996939a8`; 117-133 are in the changelog and message of the release after it).
- [!] 77. BLOCKED: `vpn2` is down since mid-November — needs: the owner suspects the Raspberry Pi's PoE HAT and will try a new one; then resume its paused checks
- [!] 78. BLOCKED: `bosest20` is off the network: no ping reply to OmniGrid in 30 days, and "host unreachable" from the PC (an earlier note took that for an answer) — needs: the owner checks its power and Wi-Fi at home; then resume its web check
- [!] 128. BLOCKED: is the SNMP community private? — needs: the next release. The live API hides it from the read-only token; the new version answers `snmp.default_community_is_public` in `GET /api/settings`, never the name itself

Last updated: 2026-12-24 — 128 can be answered once this release is live; 77 and 78 wait on the owner. The WeatherAPI key stays as it is (owner's decision).
