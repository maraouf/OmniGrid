/* global Swal */
// noinspection JSUnusedGlobalSymbols
// SPA unsaved-changes guard. One table says which forms each Admin tab holds;
// the question before leaving a tab, the dot in the Admin menu and the
// browser's own "leave site?" prompt all read it.

// `dirty` / `can` name a method or a boolean flag, `save` a method. `ready`
// names the flag that says the form has loaded: until then its live values and
// its saved copy differ without anyone having typed. `can` is the
// test-before-save gate of the tabs that have one.
const provider = (name) => ({dirty: name + 'SectionDirty', save: 'save' + name[0].toUpperCase() + name.slice(1) + 'Section'});
const ADMIN_FORMS = {
  authentication: [{dirty: 'totpPolicyDirty', save: 'saveTotpPolicy'}],
  oidc: [{dirty: 'oidcDirty', save: 'saveOidcSettings', can: 'canSaveOidc'}],
  notifications: [
    {dirty: 'providersDirty', save: 'saveProviders', can: 'canSaveNotifications'},
    {dirty: 'perEventDirty', save: 'savePerEvent'},
  ],
  portainer: [{dirty: 'portainerDirty', save: 'savePortainerSettings', can: 'canSavePortainer'}],
  registries: [{dirty: 'registriesSectionDirty', save: 'saveRegistriesSection'}],
  docker_nodes: [{dirty: 'dockerNodesDirty', save: 'saveDockerNodes', ready: 'dockerNodesLoaded'}],
  providers: ['ne', 'beszel', 'pulse', 'webmin', 'ping', 'snmp', 'httpProbe', 'serviceProbe'].map(provider),
  hosts: [{dirty: 'hostsConfigDirty', save: 'saveHostsConfig'}],
  host_groups: [{dirty: 'hostGroupsDirty', save: 'saveHostGroups'}],
  apps: [{dirty: 'appsSettingsSectionDirty', save: 'saveAppsSettingsSection'}],
  assets: [{dirty: 'assetDirty', save: 'saveAssetSettings', can: 'canSaveAsset'}],
  ssh: [{dirty: 'sshSettingsDirty', save: 'saveSshSettings'}],
  port_scan: [{dirty: 'portScanSectionDirty', save: 'savePortScanSection'}],
  public_ip: [{dirty: 'publicIpSectionDirty', save: 'savePublicIpSection'}],
  weather: [{dirty: 'weatherSectionDirty', save: 'saveWeatherSection', can: 'canSaveWeather'}],
  prayer_times: [{dirty: 'prayerTimesSectionDirty', save: 'savePrayerTimesSection'}],
  ai: [{dirty: 'aiFormDirty', save: 'saveAiSettings', can: 'canSaveAi'}],
  schedules: [{dirty: 'schedulerSettingsDirty', save: 'saveSchedulerSettings'}],
  backups: [{dirty: 'retentionDirty', save: 'saveRetention'}],
  config_backup: [{dirty: 'configBackupSectionDirty', save: 'saveConfigBackupSection'}],
  logs: [{dirty: 'logsSectionDirty', save: 'saveLogsSection'}],
  config: [{dirty: 'tuningDirty', save: 'saveTuning', ready: 'tuningLoaded'}],
  debug: [{dirty: 'debugDirty', save: 'saveDebugSettings'}],
};

// Set while a question is on screen, and while its answer is carried out (the
// move it allows passes through the same guard again).
let _asking = false;
let _answered = false;

export default {
  _flag(name) {
    return typeof this[name] === 'function' ? this[name]() : !!this[name];
  },
  // The forms of an Admin tab that hold edits not saved yet.
  dirtyAdminForms(tab) {
    if (!this.settingsLoaded || !this.isAdmin()) {
      return [];
    }
    return (ADMIN_FORMS[tab] || []).filter(f => (!f.ready || this[f.ready]) && this._flag(f.dirty));
  },
  // Names of the forms holding edits that a reload would lose.
  unsavedEdits() {
    const forms = Object.keys(ADMIN_FORMS).flatMap(tab => this.dirtyAdminForms(tab)).map(f => f.dirty);
    if (this.me && this.profileDirty()) {
      forms.push('profile');
    }
    return forms;
  },
  // Called before anything leaves the open Admin tab. True means the move must
  // wait: the question is on screen, and `go` runs if the answer allows it.
  _holdForUnsaved(go) {
    if (_answered || this.view !== 'admin') {
      return false;
    }
    if (_asking) {
      return true;
    }
    const forms = this.dirtyAdminForms(this.adminTab);
    if (!forms.length) {
      return false;
    }
    _asking = true;
    this._askUnsaved(forms).then((leave) => {
      _asking = false;
      if (leave) {
        _answered = true;
        try {
          go();
        } finally {
          _answered = false;
        }
      } else {
        // Back / Forward has already changed the address.
        this._pushRoute();
      }
    });
    return true;
  },
  // Save / Discard / Stay. Resolves true when it is fine to leave.
  async _askUnsaved(forms) {
    const tab = this.adminTab;
    const form = forms[0];
    // Saving one section reloads the settings, which would drop the edits of
    // the others, so Save is offered only for a single form that may be saved.
    const why = forms.length > 1 ? 'many' : (form.can && !this[form.can]() ? 'test' : '');
    const text = this.t('dialogs.leave_text', {tab: this.t('admin.sections.' + tab)})
      + (why ? ' ' + this.t('dialogs.leave_' + why) : '');
    const r = await Swal.fire({
      title: this.t('dialogs.leave_title'),
      text,
      icon: 'warning',
      showConfirmButton: !why,
      showDenyButton: true,
      showCancelButton: true,
      confirmButtonText: this.t('dialogs.leave_save'),
      denyButtonText: this.t('dialogs.leave_discard'),
      cancelButtonText: this.t('dialogs.leave_stay'),
      focusCancel: true,
      reverseButtons: true,
      background: this._cssVar('--surface'),
      color: this._cssVar('--text'),
      confirmButtonColor: this._cssVar('--primary'),
      denyButtonColor: this._cssVar('--danger'),
      cancelButtonColor: this._cssVar('--btn-cancel-bg'),
    });
    if (r.isConfirmed) {
      await this[form.save]();
      // A refused save has already said why; its edits are still on screen.
      return !this.dirtyAdminForms(tab).length;
    }
    if (r.isDenied) {
      await this._discardAdminForms(tab);
      return true;
    }
    return false;
  },
  // Put the tab's forms back to what is stored.
  async _discardAdminForms(tab) {
    if (tab === 'hosts') {
      this.hostsConfigDirty = false;  // else loadHostsConfig() asks again
      await this.loadHostsConfig();
    } else if (tab === 'docker_nodes') {
      await this.loadDockerNodes();
    } else {
      await Promise.all([this.loadSettings(), this.loadTuning()]);
    }
  },
};
