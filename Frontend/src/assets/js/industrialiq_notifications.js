
/* ============================================================
   IndustrialIQ - Notifications
   File: Frontend/src/assets/js/industrialiq_notifications.js

   Uses the existing FastAPI routes in src/notifications.py.
   Requires config.js and auth.js to load before this file.
   ============================================================ */

(function () {
  'use strict';

  const POLL_INTERVAL_MS = 15000;
  const POPUP_DURATION_MS = 6000;

  // Central API configuration.
  const API_BASE = (
    window.IndustrialIQConfig?.apiBase ||
    window.INDUSTRIALIQ_API_BASE ||
    window.IndustrialIQAuth?.apiBase ||
    ''
  ).replace(/\/$/, '');

  if (!API_BASE) {
    console.error(
      '[IndustrialIQ Notifications] API configuration is missing. ' +
      'Ensure config.js loads before this file.'
    );
    return;
  }

  const state = {
    initialized: false,
    knownIds: new Set(),
    baselineLoaded: false,
    unreadCount: 0,
    pollHandle: null,
    popupHandle: null,
    activeView: 'all'
  };

  const $ = (selector, root = document) => root.querySelector(selector);

  function getSession() {
    return window.IndustrialIQAuth?.getSession?.() || { token: null, user: null };
  }

  function authHeaders(json = false) {
    const session = getSession();
    const headers = {};

    if (session.token) headers.Authorization = 'Bearer ' + session.token;
    if (json) headers['Content-Type'] = 'application/json';

    return headers;
  }

  async function request(path, options = {}) {
    const response = await fetch(API_BASE + path, {
      ...options,
      headers: { ...authHeaders(), ...(options.headers || {}) }
    });

    let payload = {};

    try {
      payload = await response.json();
    } catch (_) {}

    if (!response.ok) {
      const detail = payload.detail || payload.message || `Request failed (${response.status})`;
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    }

    return payload;
  }

  function escapeHTML(value) {
    return String(value ?? '').replace(/[&<>"']/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[character]));
  }

  function relativeTime(value) {
    if (!value) return 'Just now';

    const date = new Date(value);

    if (Number.isNaN(date.getTime())) return 'Just now';

    const seconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));

    if (seconds < 60) return 'Just now';
    if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
    if (seconds < 86400) return `${Math.floor(seconds / 3600)} hr ago`;
    if (seconds < 604800) return `${Math.floor(seconds / 86400)} days ago`;

    return date.toLocaleDateString();
  }

  function levelStyle(level) {
    switch (String(level || '').toLowerCase()) {
      case 'due': return { icon: '!', color: 'danger', label: 'DUE' };
      case 'urgent': return { icon: '!', color: 'warning', label: 'URGENT' };
      default: return { icon: 'i', color: 'info', label: 'UPCOMING' };
    }
  }

  function getBadge() {
    const bell = $('a[href="#offcanvasNotification"]');

    if (!bell) return null;

    let badge = $('[data-industrialiq-unread-badge]', bell);

    if (!badge) {
      badge = document.createElement('span');
      badge.dataset.industrialiqUnreadBadge = 'true';
      badge.className = 'position-absolute top-0 start-100 translate-middle badge rounded-pill bg-danger mt-2 ms-n2';
      badge.innerHTML = '<span class="visually-hidden">unread notifications</span>';
      bell.appendChild(badge);
    }

    return badge;
  }

  function updateBadge(count) {
    state.unreadCount = Number(count) || 0;

    const badge = getBadge();

    if (!badge) return;

    const hiddenText = '<span class="visually-hidden">unread notifications</span>';

    badge.innerHTML = state.unreadCount > 0
      ? `${state.unreadCount > 99 ? '99+' : state.unreadCount}${hiddenText}`
      : hiddenText;

    badge.classList.toggle('d-none', state.unreadCount === 0);
    badge.setAttribute('aria-label', `${state.unreadCount} unread notifications`);
  }

  function notificationCard(item) {
    const style = levelStyle(item.alert_level);
    const unread = !item.is_read;

    return `
      <div class="list-group-item p-4 border-dashed border-bottom ${unread ? 'bg-body-tertiary' : ''}"
           data-notification-id="${Number(item.id)}">
        <div class="d-flex align-items-start gap-3">
          <span class="icon-shape icon-sm rounded-circle bg-${style.color}-subtle text-${style.color} flex-shrink-0">
            ${style.icon}
          </span>
          <div class="flex-grow-1 min-w-0">
            <div class="d-flex justify-content-between align-items-start gap-2">
              <div class="fw-semibold">${escapeHTML(item.title)}</div>
              ${unread ? '<span class="badge bg-primary-subtle text-primary">New</span>' : ''}
            </div>
            <div class="small text-secondary mt-1">${escapeHTML(item.message)}</div>
            <div class="small text-secondary mt-2">${escapeHTML(relativeTime(item.created_at))}</div>
            <div class="d-flex flex-wrap gap-2 mt-3">
              ${unread ? `<button type="button" class="btn btn-sm btn-outline-primary"
                data-notification-action="read" data-id="${Number(item.id)}">Mark as read</button>` : ''}
              ${!item.is_archived ? `<button type="button" class="btn btn-sm btn-outline-secondary"
                data-notification-action="archive" data-id="${Number(item.id)}">Archive</button>` : ''}
            </div>
          </div>
        </div>
      </div>`;
  }

  function renderList(view, items) {
    const paneId = view === 'following' ? '#pills-following'
      : view === 'archive' ? '#pills-archive' : '#pills-all';

    const pane = $(paneId);

    if (!pane) return;

    let list = $('.list-group', pane);

    if (!list) {
      const wrapper = $('.tab-content');

      if (!wrapper) return;

      list = document.createElement('div');
      list.className = 'list-group list-group-flush';
      pane.appendChild(list);
    }

    list.innerHTML = items.length
      ? items.map(notificationCard).join('')
      : '<div class="p-5 text-center text-secondary">No notifications to display.</div>';
  }

  async function loadView(view = state.activeView) {
    state.activeView = view;

    const result = await request(`/api/notifications?view=${encodeURIComponent(view)}&limit=100`);

    renderList(view, result.notifications || []);
    updateBadge(result.unread_count);

    return result;
  }

  function createPopup() {
    if ($('#industrialIQNotificationPopup')) return;

    const style = document.createElement('style');

    style.id = 'industrialIQNotificationStyles';

    style.textContent = `
      #industrialIQNotificationPopup {
        position: fixed; z-index: 20000; left: 50%; top: 50%;
        transform: translate(-50%, -45%); width: min(460px, calc(100vw - 32px));
        background: var(--bs-body-bg, #fff); color: var(--bs-body-color, #212529);
        border: 1px solid var(--bs-border-color, #dee2e6); border-radius: 16px;
        box-shadow: 0 18px 60px rgba(0,0,0,.28); padding: 22px;
        opacity: 0; visibility: hidden; transition: opacity .2s ease, transform .2s ease;
      }
      #industrialIQNotificationPopup.show {
        opacity: 1; visibility: visible; transform: translate(-50%, -50%);
      }
      #industrialIQNotificationPopup .iq-popup-message {
        max-height: 120px; overflow: auto; overflow-wrap: anywhere;
      }
      #industrialIQNotificationPopup .iq-popup-actions {
        display: flex; align-items: center; justify-content: space-between; gap: 12px;
        margin-top: 18px;
      }
      #industrialIQNotificationBackdrop {
        position: fixed; inset: 0; z-index: 19999; background: rgba(15,23,42,.35);
        opacity: 0; visibility: hidden; transition: opacity .2s ease;
      }
      #industrialIQNotificationBackdrop.show { opacity: 1; visibility: visible; }
    `;

    document.head.appendChild(style);

    const backdrop = document.createElement('div');

    backdrop.id = 'industrialIQNotificationBackdrop';
    backdrop.addEventListener('click', hidePopup);

    const popup = document.createElement('section');

    popup.id = 'industrialIQNotificationPopup';
    popup.setAttribute('role', 'alertdialog');
    popup.setAttribute('aria-live', 'assertive');
    popup.setAttribute('aria-label', 'New maintenance notifications');

    popup.innerHTML = `
      <div class="d-flex align-items-start gap-3">
        <div class="icon-shape icon-md rounded-circle bg-primary-subtle text-primary flex-shrink-0">
          <i class="ti ti-bell fs-4"></i>
        </div>
        <div class="flex-grow-1">
          <div class="d-flex justify-content-between align-items-start gap-3">
            <div class="fw-bold fs-5" id="iqPopupTitle">New notifications</div>
            <button type="button" class="btn-close" id="iqPopupClose" aria-label="Dismiss"></button>
          </div>
          <div class="text-secondary small mt-1" id="iqPopupCount"></div>
          <div class="iq-popup-message mt-3" id="iqPopupMessage"></div>
        </div>
      </div>
      <div class="iq-popup-actions">
        <button type="button" class="btn btn-primary" id="iqPopupView">View notifications</button>
        <button type="button" class="btn btn-link text-secondary" id="iqPopupDismiss">Dismiss</button>
      </div>`;

    document.body.append(backdrop, popup);

    $('#iqPopupClose').addEventListener('click', hidePopup);
    $('#iqPopupDismiss').addEventListener('click', hidePopup);

    $('#iqPopupView').addEventListener('click', () => {
      hidePopup();

      const panel = $('#offcanvasNotification');

      if (panel && window.bootstrap?.Offcanvas) {
        window.bootstrap.Offcanvas.getOrCreateInstance(panel).show();
      } else if (panel) {
        document.querySelector('a[href="#offcanvasNotification"]')?.click();
      }

      loadView('all').catch(console.error);
    });
  }

  function showPopup(items) {
    if (!items.length) return;

    createPopup();

    const popup = $('#industrialIQNotificationPopup');
    const backdrop = $('#industrialIQNotificationBackdrop');
    const first = items[0];
    const remaining = items.length - 1;

    $('#iqPopupTitle').textContent = items.length === 1
      ? 'New maintenance notification'
      : `${items.length} new notifications`;

    $('#iqPopupCount').textContent = items.length === 1
      ? 'A new maintenance alert has arrived.'
      : `${items.length} maintenance alerts have arrived.`;

    $('#iqPopupMessage').textContent = remaining
      ? `${first.title}: ${first.message} And ${remaining} more notification${remaining === 1 ? '' : 's'}.`
      : `${first.title}: ${first.message}`;

    backdrop.classList.add('show');
    popup.classList.add('show');

    window.clearTimeout(state.popupHandle);
    state.popupHandle = window.setTimeout(hidePopup, POPUP_DURATION_MS);
  }

  function hidePopup() {
    $('#industrialIQNotificationPopup')?.classList.remove('show');
    $('#industrialIQNotificationBackdrop')?.classList.remove('show');

    window.clearTimeout(state.popupHandle);
  }

  async function pollNotifications() {
    try {
      const result = await request('/api/notifications?view=all&limit=100');
      const items = result.notifications || [];

      if (!state.baselineLoaded) {
        items.forEach(item => state.knownIds.add(Number(item.id)));
        state.baselineLoaded = true;
      } else {
        const fresh = items.filter(item => !state.knownIds.has(Number(item.id)));

        items.forEach(item => state.knownIds.add(Number(item.id)));

        if (fresh.length) showPopup(fresh);
      }

      renderList('all', items);
      updateBadge(result.unread_count);

      // Keep the other tabs in sync when the notification panel is opened.
      if ($('#offcanvasNotification')?.classList.contains('show')) {
        if (state.activeView !== 'all') await loadView(state.activeView);
      }

    } catch (error) {
      console.error('[IndustrialIQ Notifications] Poll failed:', error.message);
    }
  }

  async function handleNotificationAction(event) {
    const button = event.target.closest('[data-notification-action]');

    if (!button) return;

    event.preventDefault();

    const id = Number(button.dataset.id);
    const action = button.dataset.notificationAction;

    if (!Number.isInteger(id)) return;

    button.disabled = true;

    try {
      if (action === 'read') {
        await request(`/api/notifications/${id}/read`, { method: 'PATCH' });
      } else if (action === 'archive') {
        await request(`/api/notifications/${id}/archive`, { method: 'PATCH' });
      }

      await loadView(state.activeView);

      if (state.activeView !== 'all') await loadView('all');

    } catch (error) {
      console.error('[IndustrialIQ Notifications] Action failed:', error.message);

      button.disabled = false;

      window.alert('Unable to update this notification: ' + error.message);
    }
  }

  function bindPanel() {
    const panel = $('#offcanvasNotification');

    if (!panel) {
      console.warn('[IndustrialIQ Notifications] #offcanvasNotification was not found.');
      return;
    }

    panel.addEventListener('click', handleNotificationAction);

    const tabViews = [
      ['#pills-all-tab', 'all'],
      ['#pills-following-tab', 'following'],
      ['#pills-archive-tab', 'archive']
    ];

    tabViews.forEach(([selector, view]) => {
      $(selector)?.addEventListener('shown.bs.tab', () => {
        loadView(view).catch(error =>
          console.error('[IndustrialIQ Notifications] Could not load tab:', error.message)
        );
      });
    });

    panel.addEventListener('shown.bs.offcanvas', () => {
      loadView(state.activeView).catch(error =>
        console.error('[IndustrialIQ Notifications] Could not load panel:', error.message)
      );
    });

    // The existing header uses a link with a tooltip for "Mark all as read".
    const markAllLink = Array.from(panel.querySelectorAll('a')).find(link =>
      (link.getAttribute('data-bs-title') || '').toLowerCase().includes('mark all as read')
    );

    if (markAllLink) {
      markAllLink.addEventListener('click', async event => {
        event.preventDefault();

        try {
          await request('/api/notifications/read-all', { method: 'POST' });

          await loadView(state.activeView);

          if (state.activeView !== 'all') await loadView('all');

        } catch (error) {
          console.error('[IndustrialIQ Notifications] Mark all read failed:', error.message);
        }
      });
    }
  }

  async function initialize() {
    if (state.initialized) return;

    state.initialized = true;

    const session = getSession();

    if (!session.token) {
      console.info('[IndustrialIQ Notifications] No authenticated session; notifications are inactive.');
      return;
    }

    createPopup();
    bindPanel();

    // First fetch establishes a baseline. Existing notifications are not announced.
    await pollNotifications();

    state.pollHandle = window.setInterval(pollNotifications, POLL_INTERVAL_MS);

    console.info('[IndustrialIQ Notifications] Initialized. Polling every 15 seconds.');
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initialize, { once: true });
  } else {
    initialize();
  }

})();
