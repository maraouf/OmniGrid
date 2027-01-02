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
  'beszel', 'bose', 'bose-dark', 'caddy', 'chaptarr', 'chromecast', 'cisco', 'cloudflare', 'cloudflared', 'database',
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

// Pictures of things rather than brands, for links that have no logo, and other
// words each is found by. Offered while an icon is typed; never picked from a
// name by themselves.
export const GENERIC_ICONS = {
  '5g': '4g lte cellular mobile internet sim',
  antenna: 'radio tower 5g 4g lte signal satellite',
  backup: 'archive storage copy',
  battery: 'ups backup power',
  bell: 'alarm alert notification doorbell',
  book: 'library read ebook wiki manual',
  building: 'office work company',
  calendar: 'date events agenda',
  camera: 'cctv nvr security video surveillance',
  car: 'vehicle garage ev charger',
  card: 'payment credit bank invoice',
  cart: 'shop store shopping order',
  chart: 'graph statistics stocks finance monitoring',
  chat: 'message talk support',
  chip: 'cpu processor board iot',
  cleaning: 'vacuum robot',
  clock: 'time hours',
  cloud: 'hosting online',
  code: 'developer git programming source',
  computer: 'desktop pc monitor screen workstation',
  controls: 'panel dashboard remote',
  database: 'sql db data',
  disk: 'hard drive storage nas ssd',
  document: 'file text notes paper',
  door: 'gate entrance garage intercom',
  download: 'downloads torrent get',
  family: 'people users group team contacts',
  fan: 'air conditioning ventilation cooling purifier',
  film: 'movie video cinema',
  folder: 'files share directory',
  ftth: 'fibre fiber gpon ont internet line',
  game: 'gaming console controller playstation xbox',
  garden: 'leaf plant nature sprinkler',
  headphones: 'podcast listen audiobook',
  health: 'pulse heartbeat fitness medical monitor',
  heart: 'love favourite donate',
  house: 'home smart',
  key: 'password access login',
  kitchen: 'food restaurant recipes cooking',
  laptop: 'notebook macbook',
  light: 'lamp bulb lighting',
  link: 'url shortcut',
  location: 'map gps place tracker',
  lock: 'secure security smart lock',
  mail: 'email inbox post',
  microphone: 'voice record podcast',
  mobile: 'smartphone cell iphone android',
  money: 'budget finance cost dollar',
  moon: 'night sleep',
  music: 'audio song',
  news: 'rss newspaper feed blog',
  package: 'box parcel delivery shipping',
  phone: 'voice voip sip telephone call pbx landline',
  photo: 'pictures gallery image',
  plug: 'socket outlet smart plug',
  power: 'electricity energy ups electric meter',
  printer: 'print scanner fax',
  router: 'modem gateway ont ftth dsl',
  school: 'education learning course university',
  server: 'rack host machine',
  settings: 'gear admin config control',
  shield: 'firewall protection security vpn antivirus',
  speaker: 'sound sonos audio alexa',
  star: 'favourite bookmark',
  sun: 'weather solar day',
  switch: 'network ethernet hub ports lan',
  tablet: 'ipad',
  temperature: 'thermometer thermostat heating climate',
  terminal: 'ssh console shell command',
  timer: 'stopwatch countdown',
  tools: 'repair wrench maintenance workshop',
  travel: 'plane flight trip airport',
  tv: 'television screen iptv',
  user: 'person account profile',
  vdsl: 'dsl adsl copper internet line',
  water: 'drop irrigation leak pool',
  website: 'globe web site internet browser www',
  wifi: 'wireless access point ap',
};
