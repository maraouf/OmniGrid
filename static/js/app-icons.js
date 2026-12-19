// noinspection NestedFunctionJS,FunctionContainsLoopsJS,FunctionWithMultipleLoopsJS,OverlyComplexFunctionJS,OverlyLongFunctionJS,OverlyLargeFunctionJS
// noinspection DuplicatedCodeFragmentJS,DuplicatedCode,ChainedFunctionCallJS,ChainedMethodCallJS,ConditionalExpressionJS,NestedConditionalExpressionJS
// noinspection RedundantConditionalExpressionJS,MagicNumberJS,JSMagicNumber,FunctionWithMultipleReturnPointsJS,IfStatementWithTooManyBranchesJS,JSForIIterationOverNonNumericKeyJS
// noinspection NestedTemplateLiteralJS
/* global Alpine, Swal, I18N, t, OG_VERSION, Terminal, FitAddon, WebLinksAddon, qrcode */
/* jshint esversion: 11, browser: true, devel: true, strict: implied, curly: false, bitwise: false, laxbreak: true, eqeqeq: false, forin: false, -W069 */
// Icon registry for the SPA's brand-icon resolver.

export const KNOWN_DARK_ICONS = new Set([
  // Pre-fix manual variants — also listed in KNOWN_ICONS as separate
  // slugs (`glinet-dark`, `portainer-dark`) for explicit-override
  // compatibility, but operators using the bare slug get the auto-swap
  // here.
  'glinet',
  'portainer',
  // Apple's bare logo is jet-black on the default file (homarr-labs
  // upstream `apple.svg`). The dark-theme variant `apple-dark.svg`
  // carries the white logo (sourced from upstream `apple-light.svg`,
  // re-saved under our standardised `-dark.svg` filename so the
  // resolver convention stays uniform: `<slug>-dark.svg` is always
  // "use this on dark theme" regardless of which side the upstream
  // calls "light" or "dark").
  'apple',
  // Apple TV+ — upstream naming matches our convention: their
  // `apple-tv-plus.svg` is the light-theme variant, their
  // `apple-tv-plus-light.svg` is the dark-theme variant (lighter
  // colours visible on dark bg). Saved locally as `apple-tv-plus.svg`
  // and `apple-tv-plus-dark.svg` respectively.
  'apple-tv-plus',
  // Synology — homarr-labs' upstream `synology.svg` is the dark-bg
  // variant (light-coloured logo); their `synology-light.svg` is the
  // light-bg variant. Saved locally as `synology.svg` (light-theme
  // default) and `synology-dark.svg` (dark-theme variant) so our
  // standard `<slug>-dark.svg` convention holds.
  'synology',
  // Dell — same upstream-`-light`-means-dark-colour-variant pattern as
  // Apple / Apple TV+. Local `dell.svg` is upstream `dell.svg`,
  // local `dell-dark.svg` is upstream `dell-light.svg`.
  'dell',
  // Amazon — same `-light`-means-dark-colour pattern. Local
  // `amazon.svg` from upstream `amazon.svg`; local `amazon-dark.svg`
  // from upstream `amazon-light.svg`.
  'amazon',
  // GitHub — the mark is near-black (#1b1f23) on the default
  // `github.svg` (homarr-labs upstream `github.svg`), invisible on a
  // dark UI; `github-dark.svg` carries the white mark (upstream
  // `github-light.svg`), so dark theme auto-swaps to it.
  'github',
  // Alienware and Bose — single-colour marks with no fill, so they draw
  // in default black and vanish on a dark UI. The `-dark.svg` files are
  // the same official marks recoloured white (the reversed form both
  // brands use on dark backgrounds) — no upstream light variant exists.
  'alienware',
  'bose',
  // Motorola — black wordmark beside a black batwing badge (white "M").
  // `motorola-dark.svg` swaps the two: white wordmark, white badge with a
  // black "M" — the reversed form for dark backgrounds.
  'motorola',
]);

export const KNOWN_ICONS = new Set([
  '5g', 'adguard-home', 'adguard-home-sync', 'alexa', 'alienware', 'alienware-dark', 'amazon', 'amazon-dark', 'ansible',
  'apache', 'apc', 'apc-ups', 'apple', 'apple-dark', 'apple-light', 'apple-tv-plus',
  'apple-tv-plus-dark', 'apple-tv-plus-light', 'apprise', 'aqara', 'armbian', 'asus', 'authentik', 'bazarr',
  'beszel', 'bose', 'bose-dark', 'caddy', 'chromecast', 'cisco', 'cloudflare', 'cloudflared', 'database',
  'ddns-updater', 'debian', 'dell', 'dell-dark', 'deluge', 'docker', 'dovecot',
  'dockge', 'dozzle', 'emby', 'esxi', 'etisalat', 'fing', 'firetv', 'flaresolverr', 'forgejo',
  'freenas', 'ftth', 'gcsr', 'gigabyte', 'github', 'github-dark', 'gitsync', 'glinet', 'glinet-dark', 'google', 'google-cloud',
  'google-home', 'grafana', 'hisense', 'homarr', 'home-assistant', 'homebridge',
  'hdhomerun', 'homepage', 'hp', 'huawei', 'humax', 'idrac', 'ikea', 'ilo',
  'influxdb', 'jellyfin', 'jellyseerr', 'seerr', 'jtech', 'kali', 'kaonmedia', 'kavita', 'keycloak',
  'komodo', 'kubernetes', 'lenovo', 'lidarr', 'linuxmint', 'lubelogger', 'mail',
  'mailcow', 'manageengine', 'mariadb', 'meta', 'microsoft', 'mikrotik', 'mongodb', 'motorola', 'motorola-dark', 'mysql',
  'myspeed', 'n8n', 'nest', 'netboot-xyz', 'netdata', 'nextcloud', 'nginx', 'nixplay',
  'nginx-proxy-manager', 'nintendo-switch', 'node-exporter', 'nzbget', 'oculus', 'omnigrid', 'openvpn', 'opnsense', 'orange',
  'pfsense', 'pi-hole', 'pihole', 'pivpn', 'playstation', 'plex',
  'portainer', 'portainer-dark', 'postgresql', 'poweredge', 'proliant', 'prometheus',
  'prowlarr', 'proxmox', 'pulse', 'qbittorrent', 'rachio', 'radarr',
  'readarr', 'reolink', 'roku', 'roundcube', 'rundeck', 'rustdesk', 'sabnzbd',
  'samsung', 'samsung-electronics', 'sandisk', 'seeedstudio', 'sensibo', 'smtp', 'somfy', 'sonarr',
  'speedtest-tracker', 'splunk', 'squid', 'stalwart', 'syncthing', 'synology', 'synology-dark', 'tailscale', 'tautulli', 'tdarr', 'telegram', 'telegram-web',
  'tracearr', 'traefik', 'transmission', 'truenas', 'truenas-core', 'truenas-scale',
  'ubiquiti', 'ubuntu', 'ui', 'unifi', 'unifiedsso', 'ups', 'upsmon', 'uptime-kuma',
  'vcenter', 'vdsl', 'veeam', 'vmware', 'vodafone', 'vsphere', 'wd', 'we',
  'webmin', 'whisparr', 'windows', 'windows-10', 'windows-server', 'wireguard', 'xiaomi',
  'zabbix',
]);
