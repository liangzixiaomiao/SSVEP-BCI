/* Experiment pages are served only after the backend confirms installation. */
import { getModules, refreshModules, getModuleStatus, installModule, uninstallModule } from './api.js';
import { navigate, registerRoute } from './router.js';
import { t, onLangChange, getLang } from './i18n/i18n.js';

const $ = id => document.getElementById(id);
const assetRoot = '/api/modules/music/assets/';

/**
 * 后端模块源错误原文与英文文案 key 的对应关系。
 * 中文界面沿用后端原文（与既有实现保持一致）；英文界面按错误类型显示本地化文案。
 */
const SOURCE_ERROR_KEYS = [
  ['未配置远程模块源', 'module.errSourceMissing'],
  ['模块源返回 HTTP', 'module.errSourceHttp'],
  ['模块源连接失败', 'module.errSourceConnect'],
  ['模块下载失败', 'module.errDownload'],
];

/**
 * 本地化后端返回的模块源错误信息。
 * @param {string} raw 后端原始错误信息
 * @returns {string} 当前语言下的展示文案
 */
function localizeSourceError(raw) {
  const text = String(raw || '');
  if (!text || getLang() !== 'en') return text;
  for (const [needle, key] of SOURCE_ERROR_KEYS) {
    if (text.includes(needle)) return t(key);
  }
  return /[\u4e00-\u9fff]/.test(text) ? t('module.errSourceUnknown') : text;
}
let moduleInfo = null, moduleScript = null, loading = null;
let changing = '', actionError = '', focusReturn = null;
let installStatus = null;

function renderCatalog() {
  const installed = !!moduleInfo?.installed;
  const installing = changing === 'install';
  const uninstalling = changing === 'uninstall';
  $('module-installed-state').textContent = actionError || (installed
    ? t('module.installedVer', { version: moduleInfo?.version || t('module.oldVersion') })
    : changing === 'install'
      ? t('module.installing')
      : moduleInfo?.error ? localizeSourceError(moduleInfo.error) : (moduleInfo?.version ? t('module.canInstall', { version: moduleInfo.version }) : t('module.checking')));
  $('module-source-error').hidden = !installed || !moduleInfo?.error;
  $('module-source-error').textContent = installed ? localizeSourceError(moduleInfo?.error) : '';
  $('module-install').hidden = installed && !moduleInfo?.update_available;
  $('module-install').disabled = changing || !moduleInfo?.available || !!moduleInfo?.busy;
  $('module-install').classList.toggle('module-action--busy', installing);
  $('module-install').textContent = installing
    ? t('module.installingShort')
    : installed
      ? t('module.updateTo', { version: moduleInfo.latest_version })
      : t('module.downloadInstall');
  const downloading = installing && installStatus?.phase === 'downloading';
  $('module-progress').hidden = !downloading;
  if (downloading) {
    const total = installStatus.total || 1;
    $('module-progress').value = Math.round(installStatus.downloaded / total * 100);
  }
  $('module-uninstall').hidden = !installed;
  $('module-uninstall').disabled = changing || !!moduleInfo?.busy;
  $('module-uninstall').classList.toggle('module-action--busy', uninstalling);
  $('module-uninstall').textContent = uninstalling ? t('module.uninstalling') : t('module.uninstall');
  const card = $('mode-music');
  card.classList.toggle('mode-card--uninstalled', !installed);
  card.setAttribute('aria-label', installed ? t('module.musicAriaEnter') : t('mode.music.aria'));
  $('music-module-state').textContent = installed ? t('module.ready') : t('module.notInstalled');
}

async function readAsset(name) {
  const response = await fetch(assetRoot + name, { cache: 'no-store' });
  if (!response.ok) throw new Error(t('module.assetLoadFailed'));
  return response.text();
}

async function loadStyle() {
  if ($('music-module-css')) return;
  const link = document.createElement('link');
  link.id = 'music-module-css'; link.rel = 'stylesheet'; link.href = assetRoot + 'music.css';
  await new Promise((resolve, reject) => {
    link.onload = resolve;
    link.onerror = () => { link.remove(); reject(new Error(t('module.styleLoadFailed'))); };
    document.head.append(link);
  });
}

async function refreshCatalog(remote = false) {
  const catalog = await (remote ? refreshModules() : getModules());
  moduleInfo = (catalog?.modules || []).find(item => item.id === 'music') || null;
  actionError = '';
  renderCatalog();
  window.dispatchEvent(new Event('app:modules-changed'));
}

function closeManager() {
  if (changing) return;
  $('module-manager-modal').hidden = true;
  focusReturn?.focus();
}

async function openManager() {
  if ($('module-manager-modal').hidden) focusReturn = document.activeElement;
  $('module-manager-modal').hidden = false;
  $('module-manager-close').focus();
  try {
    await refreshCatalog(true);
  } catch (error) {
    console.error('module catalog failed', error);
    moduleInfo = null;
    actionError = t('module.statusReadFailed');
    renderCatalog();
  }
}

async function loadPages() {
  if (moduleScript) return;
  if (loading) return loading;
  loading = (async () => {
    await loadStyle();
    if (!$('page-music')) {
      const template = document.createElement('template');
      template.innerHTML = await readAsset('pages.html');
      document.querySelector('.app-body').append(template.content);
    }
    moduleScript = await import(assetRoot + 'music.js');
  })().finally(() => { loading = null; });
  return loading;
}

async function beforeMusicPage() {
  try {
    await refreshCatalog();
    if (!moduleInfo?.installed) {
      await navigate('#mode'); await openManager(); return false;
    }
    await loadPages(); return true;
  } catch (error) {
    await navigate('#mode'); await openManager();
    console.error('module page failed', error); return false;
  }
}

async function installMusic() {
  if (changing) return;
  if (!moduleInfo?.available) return;
  const updating = !!moduleInfo.installed;
  changing = 'install'; installStatus = null; renderCatalog();
  const progressTimer = setInterval(async () => {
    try { installStatus = await getModuleStatus('music'); renderCatalog(); } catch (_) {}
  }, 350);
  try {
    await installModule('music');
    await refreshCatalog();
    if (updating) {
      history.replaceState(null, '', window.location.pathname + '#mode'); window.location.reload();
      return;
    }
  } catch (error) {
    console.error('module installation failed', error);
    actionError = error.message || t('module.installFailed');
  } finally {
    clearInterval(progressTimer);
    changing = ''; installStatus = null; renderCatalog();
    if (!$('module-manager-modal').hidden) (moduleInfo?.installed ? $('module-uninstall') : $('module-install')).focus();
  }
}

export async function initOptionalModules() {
  registerRoute('#music', {
    pageId: 'page-music', beforeEnter: beforeMusicPage,
    onEnter: () => moduleScript.enterMusicPage(), onLeave: () => moduleScript?.leaveMusicPage(),
  });
  registerRoute('#music-export', {
    pageId: 'page-music-export', beforeEnter: beforeMusicPage,
    onEnter: () => moduleScript.enterMusicExportPage(), onLeave: () => moduleScript?.leaveMusicExportPage(),
  });
  $('btn-module-manager').onclick = openManager;
  $('mode-music').onclick = () => {
    if (changing) return;
    if (moduleInfo?.installed) void navigate('#music');
    else void openManager();
  };
  $('module-manager-close').onclick = closeManager;
  $('module-manager-modal').onclick = event => { if (event.target === $('module-manager-modal')) closeManager(); };
  document.addEventListener('keydown', event => {
    if ($('module-manager-modal').hidden) return;
    if (event.key === 'Escape') { event.preventDefault(); closeManager(); }
    if (event.key === 'Tab') {
      const buttons = [...$('module-manager-modal').querySelectorAll('button')].filter(el => !el.hidden && !el.disabled);
      const first = buttons[0], last = buttons[buttons.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    }
  });
  $('module-install').onclick = installMusic;
  $('module-uninstall').onclick = async () => {
    if (changing) return;
    changing = 'uninstall'; renderCatalog();
    try {
      await uninstallModule('music');
      // Reload clears cached module event handlers before any later reinstall.
      history.replaceState(null, '', window.location.pathname + '#mode'); window.location.reload();
    } catch (error) {
      console.error('module uninstall failed', error);
      actionError = t('module.uninstallFailed');
      changing = ''; renderCatalog();
    }
  };
  renderCatalog();
  // 语言切换：仅重渲染安装状态文案，不打断进行中的安装/卸载流程。
  onLangChange(() => { renderCatalog(); });
  try { await refreshCatalog(); } catch (error) { console.error('module catalog failed', error); }
}
