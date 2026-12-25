# Queue
Trimmed 2026-12-25: finished items removed — they are in git history (`git log -p -- QUEUE.md`, last full copy at `7e9ea74d`; 139 is in the changelog and message of the release after it).
- [!] 77. BLOCKED: `vpn2` is down since mid-November — needs: the owner suspects the Raspberry Pi's PoE HAT and will try a new one; then resume its paused checks
- [!] 78. BLOCKED: `bosest20` is off the network: no ping reply to OmniGrid in 30 days, and "host unreachable" from the PC (an earlier note took that for an answer) — needs: the owner checks its power and Wi-Fi at home; then resume its web check
- [ ] 138. `wdmycloud` shows a wrong disk ▼ (72 % against a normal 83 %): its readings before 1.6.75 counted one volume twice — nothing to build, the old readings age out; look again after 2026-12-28
- [!] 140. BLOCKED: `winserver2019` is at 100 % CPU every night from about 03:40 to 08:15 UTC, with flat memory and disk use — needs: the owner reads its busiest programs (the PC's login isn't accepted there, Netdata doesn't answer, OmniGrid stores no process list)

Last updated: 2026-12-25 — 77, 78 and 140 wait on the owner, 138 on the date. The WeatherAPI key stays as it is (owner's decision).
