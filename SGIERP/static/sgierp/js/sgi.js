/* ============================================================
   SGIERP — Main JavaScript
   ============================================================ */

// ---- Page Loader ----
function showPageLoader() {
  const loader = document.getElementById('pageLoader');
  if (loader) loader.classList.add('active');
}

function hidePageLoader() {
  const loader = document.getElementById('pageLoader');
  if (loader) loader.classList.remove('active');
}

// Show loader on all link clicks (except for same-page anchors)
document.addEventListener('DOMContentLoaded', function () {
  // Hide loader on page load
  hidePageLoader();

  // Start the once-a-day scan independently of page rendering. Failures are
  // intentionally ignored so notifications can never block normal navigation.
  const alertsWidget = document.querySelector('[data-alerts-widget]');
  if (alertsWidget) {
    const alertsList = alertsWidget.querySelector('[data-alerts-list]');
    const alertsPopover = alertsWidget.querySelector('[data-alerts-popover]');
    let popoverIdleTimer = null;
    const closeAlertsPopover = () => {
      if (popoverIdleTimer) window.clearTimeout(popoverIdleTimer);
      popoverIdleTimer = null;
      if (alertsPopover) alertsPopover.hidden = true;
    };
    const resetPopoverIdleTimer = () => {
      if (!alertsPopover || alertsPopover.hidden) return;
      if (popoverIdleTimer) window.clearTimeout(popoverIdleTimer);
      popoverIdleTimer = window.setTimeout(closeAlertsPopover, 5000);
    };
    const pausePopoverIdleTimer = () => {
      if (popoverIdleTimer) window.clearTimeout(popoverIdleTimer);
      popoverIdleTimer = null;
    };
    alertsPopover?.querySelector('[data-alerts-close]')?.addEventListener('click', closeAlertsPopover);
    alertsPopover?.addEventListener('pointerenter', pausePopoverIdleTimer);
    alertsPopover?.addEventListener('pointerleave', resetPopoverIdleTimer);
    alertsPopover?.addEventListener('focusout', event => {
      if (!alertsPopover.contains(event.relatedTarget)) resetPopoverIdleTimer();
    });
    ['pointermove', 'pointerdown', 'focusin', 'keydown'].forEach(eventName => {
      alertsPopover?.addEventListener(eventName, resetPopoverIdleTimer);
    });
    const alertsPageUrl = alertsWidget.dataset.alertsUrl;
    const isDashboard = alertsWidget.dataset.dashboard === 'true';
    const isAlertsPage = alertsWidget.dataset.alertPage === 'true';
    const today = alertsWidget.dataset.today;
    const cacheKey = `sgi-alert-scan-cache:${alertsWidget.dataset.alertUser}:${today}`;
    const popupKey = `sgi-alert-popup-v2:${alertsWidget.dataset.alertUser}:${today}:daily`;
    const renderAlerts = (data) => {
      document.querySelectorAll('[data-alert-count]').forEach(badge => {
        const count = Number(data.unread_count || 0);
        badge.textContent = count > 99 ? '99+' : String(count);
        badge.hidden = count === 0;
      });
    };
    const showDesktopPopups = (alerts) => {
      if (!window.matchMedia('(min-width: 993px)').matches || !alerts.length || !alertsList || !alertsPopover) return;
      if (!isDashboard) {
        try {
          if (localStorage.getItem(popupKey)) return;
          localStorage.setItem(popupKey, '1');
        } catch (_) {}
      }

      let page = 0;
      const pageSize = 4;
      const renderPage = () => {
        const pageAlerts = alerts.slice(page * pageSize, (page + 1) * pageSize);
        alertsList.replaceChildren();
        pageAlerts.forEach(alert => {
          const row = document.createElement('a');
          row.className = 'alerts-popover-item';
          row.href = alertsPageUrl;
          row.textContent = `Item ${alert.item_code} in ${alert.process_name} for ${alert.age_days} days at ${alert.assignee_name}`;
          alertsList.append(row);
        });
        const oldFooter = alertsPopover.querySelector('.alerts-popover-footer');
        oldFooter?.remove();
        if (alerts.length > pageSize) {
          const footer = document.createElement('div');
          footer.className = 'alerts-popover-footer';
          const range = document.createElement('span');
          const first = page * pageSize + 1;
          const last = Math.min((page + 1) * pageSize, alerts.length);
          range.textContent = `${first}–${last} of ${alerts.length}`;
          const controls = document.createElement('div');
          const previous = document.createElement('button');
          previous.type = 'button';
          previous.textContent = 'Previous';
          previous.disabled = page === 0;
          previous.addEventListener('click', () => { page -= 1; renderPage(); });
          const next = document.createElement('button');
          next.type = 'button';
          next.textContent = 'Next 4';
          next.disabled = (page + 1) * pageSize >= alerts.length;
          next.addEventListener('click', () => { page += 1; renderPage(); });
          controls.append(previous, next);
          footer.append(range, controls);
          alertsPopover.append(footer);
        }
        alertsPopover.hidden = false;
        resetPopoverIdleTimer();
      };
      renderPage();
    };
    const displayData = data => {
      renderAlerts(data);
      showDesktopPopups(isDashboard ? (data.today_alerts || data.alerts || []) : (data.unread_alerts || data.alerts || []));
    };

    let cachedData = null;
    const params = new URLSearchParams(window.location.search);
    const forceRescan = params.get('alerts_rescan') === '1';
    try {
      cachedData = JSON.parse(localStorage.getItem(cacheKey) || 'null');
      if (!cachedData || cachedData.today !== today || forceRescan) cachedData = null;
      if (forceRescan) {
        localStorage.removeItem(cacheKey);
        localStorage.removeItem(popupKey);
      }
    } catch (_) { cachedData = null; }

    if (isAlertsPage && cachedData) {
      cachedData.unread_alerts = [];
      cachedData.unread_count = 0;
      const visibleIds = new Set([...document.querySelectorAll('[data-alert-id]')].map(row => row.dataset.alertId));
      cachedData.today_alerts = (cachedData.today_alerts || []).filter(alert => visibleIds.has(String(alert.id)));
      try { localStorage.setItem(cacheKey, JSON.stringify(cachedData)); } catch (_) {}
    }

    if (forceRescan) {
      params.delete('alerts_rescan');
      const nextUrl = `${window.location.pathname}${params.toString() ? `?${params}` : ''}${window.location.hash}`;
      window.history.replaceState({}, '', nextUrl);
    }

    if (cachedData && !isAlertsPage) {
      displayData(cachedData);
    } else {
      const checkUrl = new URL(alertsWidget.dataset.checkUrl, window.location.href);
      if (isDashboard) checkUrl.searchParams.set('dashboard', '1');
      if (isAlertsPage) checkUrl.searchParams.set('alert_page', '1');
      fetch(checkUrl, {
        method: 'GET',
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { 'X-Requested-With': 'XMLHttpRequest' },
      }).then(response => response.ok ? response.json() : null)
        .then(data => {
          if (!data) return;
          data.today = data.today || today;
          try { localStorage.setItem(cacheKey, JSON.stringify(data)); } catch (_) {}
          displayData(data);
        })
        .catch(() => {});
    }
  }

  document.addEventListener('submit', function(event) {
    const form = event.target instanceof Element ? event.target.closest('form[data-delete-action]') : null;
    if (!form) return;

    if (form.dataset.deleteConfirm && !window.confirm(form.dataset.deleteConfirm)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }

    const passcode = window.prompt('Enter the 4-digit delete passcode:');
    if (passcode === null) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    if (!/^\d{4}$/.test(passcode)) {
      window.alert('Enter exactly 4 digits. Nothing was deleted.');
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }

    let passcodeInput = form.querySelector('input[name="delete_passcode"]');
    if (!passcodeInput) {
      passcodeInput = document.createElement('input');
      passcodeInput.type = 'hidden';
      passcodeInput.name = 'delete_passcode';
      form.appendChild(passcodeInput);
    }
    passcodeInput.value = passcode;
  }, true);

  // Shared keyboard behavior for lookup/autocomplete fields across the site.
  document.addEventListener('keydown', function(event) {
    const input = event.target instanceof Element ? event.target.closest(
      '.bom-autocomplete input, .autocomplete-wrapper input, .dispatch-product-picker input, .dispatch-item-picker input'
    ) : null;
    if (!input) return;

    const wrapper = input.closest('.bom-autocomplete, .autocomplete-wrapper, .dispatch-product-picker, .dispatch-item-picker');
    const suggestions = wrapper?.querySelector('.bom-suggestions, .autocomplete-suggestions');
    const options = [...(suggestions?.querySelectorAll('.bom-suggestion, .suggestion-item') || [])];

    if (event.key === 'Enter') {
      event.preventDefault();
      event.stopPropagation();
      if (!suggestions?.classList.contains('show') || !options.length) return;
      const active = options.find(option => option.classList.contains('keyboard-active')) || options[0];
      if (active.classList.contains('bom-suggestion')) {
        active.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
      } else {
        active.click();
      }
      return;
    }

    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    if (!suggestions?.classList.contains('show') || !options.length) return;
    event.preventDefault();
    const currentIndex = options.findIndex(option => option.classList.contains('keyboard-active'));
    const step = event.key === 'ArrowDown' ? 1 : -1;
    const nextIndex = currentIndex < 0
      ? (step > 0 ? 0 : options.length - 1)
      : (currentIndex + step + options.length) % options.length;
    options.forEach((option, index) => {
      const active = index === nextIndex;
      option.classList.toggle('keyboard-active', active);
      option.setAttribute('aria-selected', String(active));
    });
    options[nextIndex].scrollIntoView?.({ block: 'nearest' });
  }, true);

  const imagePreview = document.getElementById('imagePreview');
  const previewImage = document.getElementById('imagePreviewContent');
  let imageZoom = 1;
  let imageBaseWidth = 0;
  const fitPreviewImage = () => {
    if (!previewImage?.naturalWidth || !previewImage?.naturalHeight) return;
    const fitScale = Math.min((window.innerWidth * 0.92) / previewImage.naturalWidth,
      (window.innerHeight * 0.78) / previewImage.naturalHeight, 1);
    imageBaseWidth = previewImage.naturalWidth * fitScale;
    applyImageZoom();
  };
  const applyImageZoom = () => {
    if (previewImage && imageBaseWidth) previewImage.style.width = `${imageBaseWidth * imageZoom}px`;
  };
  const setImageZoom = (zoom) => {
    imageZoom = Math.max(0.5, Math.min(4, zoom));
    applyImageZoom();
  };
  previewImage?.addEventListener('load', fitPreviewImage);
  document.getElementById('imageZoomIn')?.addEventListener('click', () => setImageZoom(imageZoom + 0.25));
  document.getElementById('imageZoomOut')?.addEventListener('click', () => setImageZoom(imageZoom - 0.25));
  document.getElementById('imageZoomReset')?.addEventListener('click', () => setImageZoom(1));
  const closeImagePreview = () => {
    imagePreview?.classList.remove('active');
    imagePreview?.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('image-preview-open');
    if (previewImage) previewImage.src = '';
    setImageZoom(1);
  };
  document.addEventListener('click', function (event) {
    const alertCard = event.target instanceof Element ? event.target.closest('[data-alert-item-url]') : null;
    if (alertCard && !event.target.closest('a, button, form')) window.location.href = alertCard.dataset.alertItemUrl;
    const thumbnail = event.target.closest('.item-image-thumb');
    if (thumbnail && imagePreview && previewImage) {
      event.preventDefault();
      imageBaseWidth = 0;
      previewImage.src = thumbnail.currentSrc || thumbnail.src;
      previewImage.alt = thumbnail.alt || 'Enlarged image';
      if (previewImage.complete) fitPreviewImage();
      setImageZoom(1);
      imagePreview.classList.add('active');
      imagePreview.setAttribute('aria-hidden', 'false');
      document.body.classList.add('image-preview-open');
      return;
    }
    if (event.target === imagePreview || event.target.closest('#imagePreviewClose')) closeImagePreview();
  });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') closeImagePreview();
    const alertCard = event.target instanceof Element ? event.target.closest('[data-alert-item-url]') : null;
    if (alertCard && !event.target.closest('a, button, form') && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      window.location.href = alertCard.dataset.alertItemUrl;
    }
  });

  // Show loader when clicking links
  document.querySelectorAll('a[href]').forEach(link => {
    link.addEventListener('click', function(e) {
      const href = this.getAttribute('href');
      // Image thumbnails inside item links open the shared preview. Do not
      // leave the page loader active when that click is cancelled for preview.
      if (e.target instanceof Element && e.target.closest('.item-image-thumb')) return;
      // Skip if it's a same-page anchor, mailto, tel, or has data-confirm
      if (href.startsWith('#') || href.startsWith('mailto:') || href.startsWith('tel:') ||
          this.hasAttribute('download') || this.hasAttribute('data-confirm') ||
          this.target === '_blank' || this.classList.contains('no-loader')) {
        return;
      }
      showPageLoader();
    });
  });

  // Show loader on form submissions
  document.querySelectorAll('form').forEach(form => {
    form.addEventListener('submit', function(e) {
      if (e.defaultPrevented) return;
      showPageLoader();
    });
  });
});

// Pages restored with the browser back/forward cache do not fire DOMContentLoaded.
window.addEventListener('pageshow', hidePageLoader);
window.addEventListener('popstate', hidePageLoader);

// ---- Sidebar Toggle ----
document.addEventListener('DOMContentLoaded', function () {

  const sidebar = document.getElementById('sgiSidebar');
  const main = document.getElementById('sgiMain');
  const toggleBtn = document.getElementById('sidebarToggle');
  const overlay = document.getElementById('sidebarOverlay');

  const isMobile = () => window.innerWidth < 993;

  if (toggleBtn) {
    toggleBtn.addEventListener('click', function () {
      if (isMobile()) {
        sidebar.classList.toggle('mobile-open');
        overlay.classList.toggle('active');
      } else {
        sidebar.classList.toggle('collapsed');
        main.classList.toggle('sidebar-collapsed');
        localStorage.setItem('sgiSidebarCollapsed', sidebar.classList.contains('collapsed') ? '1' : '0');
      }
    });
  }

  if (overlay) {
    overlay.addEventListener('click', function () {
      sidebar.classList.remove('mobile-open');
      overlay.classList.remove('active');
    });
  }

  // Restore sidebar state on desktop
  if (!isMobile() && localStorage.getItem('sgiSidebarCollapsed') === '1') {
    sidebar?.classList.add('collapsed');
    main?.classList.add('sidebar-collapsed');
  }

  // ---- Alert dismiss ----
  document.querySelectorAll('.alert-close').forEach(btn => {
    btn.addEventListener('click', function () {
      this.closest('.sgi-alert')?.remove();
    });
  });

  // Auto-dismiss alerts after 5 seconds
  document.querySelectorAll('.sgi-alert:not(.sgi-alert-error)').forEach(alert => {
    setTimeout(() => {
      alert.style.transition = 'opacity 0.5s';
      alert.style.opacity = '0';
      setTimeout(() => alert.remove(), 500);
    }, 5000);
  });

  // ---- Dropdown menus ----
  document.querySelectorAll('[data-dropdown]').forEach(trigger => {
    trigger.addEventListener('click', function (e) {
      e.stopPropagation();
      const menu = document.getElementById(this.dataset.dropdown);
      if (menu) menu.classList.toggle('open');
    });
  });
  document.addEventListener('click', () => {
    document.querySelectorAll('.sgi-dropdown-menu.open').forEach(m => m.classList.remove('open'));
  });

  // ---- Password show/hide ----
  document.querySelectorAll('[data-show-password]').forEach(btn => {
    btn.addEventListener('click', function () {
      const inputId = this.dataset.showPassword;
      const input = document.getElementById(inputId);
      if (input) {
        if (input.type === 'password') {
          input.type = 'text';
          this.innerHTML = '<i class="bi bi-eye-slash"></i>';
        } else {
          input.type = 'password';
          this.innerHTML = '<i class="bi bi-eye"></i>';
        }
      }
    });
  });

  // ---- Confirm dialogs ----
  document.querySelectorAll('[data-confirm]').forEach(el => {
    el.addEventListener('click', function (e) {
      if (!confirm(this.dataset.confirm || 'Are you sure?')) {
        e.preventDefault();
      }
    });
  });

  // ---- Duration counters ----
  document.querySelectorAll('[data-started-at]').forEach(el => {
    const startedAt = new Date(el.dataset.startedAt);
    if (isNaN(startedAt)) return;

    function update() {
      const diff = Math.floor((Date.now() - startedAt) / 1000);
      const h = Math.floor(diff / 3600);
      const m = Math.floor((diff % 3600) / 60);
      const s = diff % 60;
      el.textContent = h > 0
        ? `${h}h ${m}m`
        : m > 0
        ? `${m}m ${s}s`
        : `${s}s`;
    }
    update();
    setInterval(update, 1000);
  });

  // ---- BOM Editor ----
  initBomEditor();

  // ---- Dispatch machine count change ----
  const machineCountInput = document.getElementById('machineCount');
  if (machineCountInput) {
    machineCountInput.addEventListener('change', function() {
      const form = this.closest('form');
      if (form) {
        const url = new URL(window.location.href);
        const machineId = document.getElementById('machineSelect')?.value;
        if (machineId) {
          url.searchParams.delete('item');
          url.searchParams.set('machine', machineId);
          url.searchParams.set('count', this.value);
          window.location.href = url.toString();
        }
      }
    });
  }

  const machineSelect = document.getElementById('machineSelect');
  if (machineSelect) {
    machineSelect.addEventListener('change', function() {
      const url = new URL(window.location.href);
      url.searchParams.delete('item');
      url.searchParams.set('machine', this.value);
      url.searchParams.set('count', document.getElementById('machineCount')?.value || 1);
      window.location.href = url.toString();
    });
  }

});


// ---- BOM Editor ----
function initBomEditor() {
  const bomContainer = document.getElementById('bomTableBody');
  const addBomBtn = document.getElementById('addBomRow');
  const bomDataInput = document.getElementById('bomData');
  const bomItemsData = document.getElementById('bomItemsData');
  const bomPagination = document.getElementById('bomPagination');
  const bomSearchInput = document.getElementById('bomSearch');
  const bomSearchButton = document.getElementById('bomSearchButton');
  const openBulkImportBtn = document.getElementById('openBulkImportBom');
  const bulkImportBtn = document.getElementById('bulkImportBom');
  const bulkImportDialog = document.getElementById('bulkImportDialog');
  const closeBulkImportBtn = document.getElementById('closeBulkImportDialog');
  const bulkPrefixInput = document.getElementById('bulkItemPrefix');
  const bulkQuantityInput = document.getElementById('bulkItemQuantity');
  const bulkStatus = document.getElementById('bulkImportStatus');
  const loadingOverlay = document.getElementById('machineLoadingOverlay');
  const loadingMessage = document.getElementById('machineLoadingMessage');
  const machineForm = document.getElementById('machineForm');

  if (!bomContainer || !addBomBtn || !bomDataInput) return;

  // Keep Enter from triggering the form's implicit submit. Saving is done
  // through the explicit Save Changes / Create Product button.
  machineForm?.addEventListener('keydown', function(event) {
    if (event.key !== 'Enter' || event.target.matches('textarea')) return;
    event.preventDefault();
    if (event.target === bomSearchInput) {
      bomSearchInput.dispatchEvent(new Event('input', { bubbles: true }));
    }
  });

  function setMachineBusy(message, isBusy) {
    if (!loadingOverlay) return;
    loadingMessage.textContent = message;
    loadingOverlay.style.display = isBusy ? 'flex' : 'none';
    loadingOverlay.setAttribute('aria-hidden', isBusy ? 'false' : 'true');
  }

  let items = [];
  try { items = JSON.parse(bomItemsData?.textContent || '[]'); } catch(e) {}
  const itemsById = new Map(items.map(item => [String(item.id), {
    ...item, id: String(item.id), label: `${item.code} — ${item.name}`,
  }]));

  let bomRows = [];
  try { bomRows = JSON.parse(bomDataInput.value || '[]'); } catch(e) {}
  const bomQuantityTotal = document.getElementById('bomQuantityTotal');
  let bomSearchQuery = '';

  function getFilteredBomRows() {
    return bomRows.map((row, index) => ({ row, index })).filter(({ row }) => {
      if (!bomSearchQuery) return true;
      const item = itemsById.get(String(row.item_id));
      const searchable = [row.item_id, row.item_code, row.item_name, row.item_label, item?.code, item?.name]
        .filter(Boolean).join(' ').toLowerCase();
      return searchable.includes(bomSearchQuery);
    });
  }

  function captureVisibleBomEdits() {
    bomContainer.querySelectorAll('.bom-item-select').forEach(input => {
      const row = bomRows[Number(input.dataset.idx)];
      if (!row) return;
      const currentSelection = itemsById.get(String(row.item_id));
      const selected = currentSelection?.label === input.value
        ? currentSelection
        : [...itemsById.values()].find(item => item.label === input.value);
      if (selected) {
        row.item_id = selected.id;
        row.item_label = selected.label;
        row.item_code = selected.code;
        row.item_name = selected.name;
        row.item_image = selected.image || '';
      } else {
        row.item_id = '';
        row.item_label = input.value;
        row.item_code = '';
        row.item_name = '';
        row.item_image = '';
      }
    });
    bomContainer.querySelectorAll('.bom-qty-input').forEach(input => {
      const row = bomRows[Number(input.dataset.idx)];
      if (row) row.quantity = parseFloat(input.value) || 0;
    });
    syncBomData();
  }

  machineForm?.addEventListener('submit', function() {
    captureVisibleBomEdits();
    setMachineBusy('Saving machine and BOM…', true);
  });
  const defaultPageSize = bomPagination?.dataset.defaultPerPage || '20';
  let bomPageSize = defaultPageSize === 'all' ? Infinity : (parseInt(defaultPageSize, 10) || 20);
  let bomCurrentPage = 1;

  bomSearchInput?.addEventListener('input', function() {
    captureVisibleBomEdits();
    bomSearchQuery = this.value.trim().toLowerCase();
    bomCurrentPage = 1;
    renderRows();
  });
  bomSearchButton?.addEventListener('click', function() {
    bomSearchInput?.dispatchEvent(new Event('input', { bubbles: true }));
  });

  function updateBomPagination() {
    if (!bomPagination) return;
    const total = getFilteredBomRows().length;
    if (!total) {
      bomPagination.innerHTML = '';
      return;
    }
    const totalPages = bomPageSize === Infinity ? 1 : Math.ceil(total / bomPageSize);
    bomCurrentPage = Math.min(Math.max(1, bomCurrentPage), totalPages);
    const start = bomPageSize === Infinity ? 1 : ((bomCurrentPage - 1) * bomPageSize + 1);
    const end = bomPageSize === Infinity ? total : Math.min(bomCurrentPage * bomPageSize, total);
    bomPagination.innerHTML = '';

    const container = document.createElement('div');
    container.className = 'pagination-container';
    const info = document.createElement('div');
    info.className = 'pagination-info';
    info.textContent = `Showing ${start}-${end} of ${total}`;
    container.appendChild(info);

    const controls = document.createElement('div');
    controls.className = 'pagination-controls';
    const nav = document.createElement('div');
    nav.className = 'pagination-nav';
    const previous = document.createElement('button');
    previous.type = 'button';
    previous.className = `pagination-btn pagination-btn-large${bomCurrentPage === 1 ? ' disabled' : ''}`;
    previous.innerHTML = '<i class="bi bi-chevron-left"></i>';
    previous.disabled = bomCurrentPage === 1;
    previous.title = 'Previous Page';
    previous.addEventListener('click', () => { captureVisibleBomEdits(); bomCurrentPage--; renderRows(); });
    nav.appendChild(previous);

    const ranges = document.createElement('div');
    ranges.className = 'pagination-ranges';
    for (let page = Math.max(1, bomCurrentPage - 2); page <= Math.min(totalPages, bomCurrentPage + 2); page++) {
      const pageButton = document.createElement('button');
      pageButton.type = 'button';
      pageButton.className = `pagination-range${page === bomCurrentPage ? ' active' : ''}`;
      pageButton.textContent = page;
      pageButton.addEventListener('click', () => { captureVisibleBomEdits(); bomCurrentPage = page; renderRows(); });
      ranges.appendChild(pageButton);
    }
    nav.appendChild(ranges);

    const next = document.createElement('button');
    next.type = 'button';
    next.className = `pagination-btn pagination-btn-large${bomCurrentPage === totalPages ? ' disabled' : ''}`;
    next.innerHTML = '<i class="bi bi-chevron-right"></i>';
    next.disabled = bomCurrentPage === totalPages;
    next.title = 'Next Page';
    next.addEventListener('click', () => { captureVisibleBomEdits(); bomCurrentPage++; renderRows(); });
    nav.appendChild(next);
    controls.appendChild(nav);

    const dropdown = document.createElement('div');
    dropdown.className = 'pagination-dropdown';
    const select = document.createElement('select');
    select.className = 'sgi-select pagination-select';
    select.setAttribute('aria-label', 'Rows per page');
    [['20', '20'], ['50', '50'], ['100', '100'], ['500', '500'], ['all', 'All']].forEach(([value, label]) => {
      const option = document.createElement('option');
      option.value = value;
      option.textContent = label;
      option.selected = (value === 'all' && bomPageSize === Infinity) || Number(value) === bomPageSize;
      select.appendChild(option);
    });
    select.addEventListener('change', function() {
      captureVisibleBomEdits();
      bomPageSize = this.value === 'all' ? Infinity : Number(this.value);
      bomCurrentPage = 1;
      renderRows();
    });
    dropdown.append(select, Object.assign(document.createElement('span'), { className: 'pagination-label', textContent: 'rows' }));
    controls.appendChild(dropdown);
    container.appendChild(controls);
    bomPagination.appendChild(container);
  }

  function renderRows(showLoading = true) {
    const render = () => {
    bomContainer.innerHTML = '';
    if (bomQuantityTotal) {
      bomQuantityTotal.textContent = bomRows.filter(row => row.item_id)
        .reduce((total, row) => total + (Number(row.quantity) || 0), 0).toFixed(2);
    }
    updateBomPagination();
    if (bomRows.length === 0) {
      bomContainer.innerHTML = '<tr><td colspan="4" class="text-muted" style="padding:20px;text-align:center;">No components added yet. Click "Add Component".</td></tr>';
      return;
    }
    const visibleRows = getFilteredBomRows();
    if (visibleRows.length === 0) {
      bomContainer.innerHTML = '<tr><td colspan="4" class="text-muted" style="padding:20px;text-align:center;">No BOM components match your search.</td></tr>';
      return;
    }
    const pageStart = bomPageSize === Infinity ? 0 : (bomCurrentPage - 1) * bomPageSize;
    const pageEnd = bomPageSize === Infinity ? visibleRows.length : Math.min(pageStart + bomPageSize, visibleRows.length);
    visibleRows.slice(pageStart, pageEnd).forEach(({ row, index: idx }) => {
      const tr = document.createElement('tr');
      const selected = row.item_label || (row.item_code ? `${row.item_code} — ${row.item_name || ''}` : '');
      tr.innerHTML = `
        <td style="padding:8px 12px;">${idx + 1}</td>
        <td style="padding:8px 12px;">
          <div class="bom-autocomplete">
            <div style="display:flex;align-items:center;gap:8px;">
          <img class="bom-selected-image item-image-thumb" alt="" loading="lazy" decoding="async"
            style="width:42px;height:42px;object-fit:cover;border-radius:5px;border:1px solid var(--sgi-border);cursor:zoom-in;${row.item_image ? '' : 'display:none;'}">
              <input type="text" class="sgi-input bom-item-select" data-idx="${idx}"
                value="${selected.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;')}"
                placeholder="Search item code or name" autocomplete="off" style="width:100%;">
            </div>
            <div class="bom-suggestions" role="listbox"></div>
          </div>
        </td>
        <td style="padding:8px 12px;">
          <input type="number" class="sgi-input bom-qty-input" data-idx="${idx}"
            value="${row.quantity || ''}" min="0.01" step="0.01" style="width:100px;">
        </td>
        <td style="padding:8px 12px;">
          <button type="button" class="bom-row-remove" data-idx="${idx}" title="Remove">
            <i class="bi bi-trash3"></i>
          </button>
        </td>
      `;
      const selectedImage = tr.querySelector('.bom-selected-image');
      selectedImage.alt = row.item_name || row.item_label || '';
      if (row.item_image) selectedImage.src = row.item_image;
      bomContainer.appendChild(tr);
    });

    // Bind events
    bomContainer.querySelectorAll('.bom-item-select').forEach(input => {
      const suggestions = input.closest('.bom-autocomplete').querySelector('.bom-suggestions');
      let searchRevision = 0;
      const showSuggestions = (query = '') => {
        const revision = ++searchRevision;
        suggestions.innerHTML = '<div style="padding:10px 12px;color:var(--sgi-text-muted);"><span class="spinner-border spinner-border-sm" aria-hidden="true"></span> Searching items…</div>';
        suggestions.classList.add('show');
        suggestions.setAttribute('aria-busy', 'true');
        window.requestAnimationFrame(() => {
        if (revision !== searchRevision) return;
        const normalizedQuery = query.trim().toLowerCase();
        const currentIndex = +input.dataset.idx;
        const selectedElsewhere = new Set(
          bomRows
            .filter((row, index) => index !== currentIndex && row.item_id)
            .map(row => String(row.item_id))
        );
        const matches = items.filter(item =>
          !selectedElsewhere.has(String(item.id)) && (
            item.code.toLowerCase().includes(normalizedQuery) ||
            item.name.toLowerCase().includes(normalizedQuery)
          )
        ).slice(0, 50);
        suggestions.replaceChildren();
        matches.forEach(item => {
          const option = document.createElement('div');
          option.className = 'bom-suggestion';
          option.setAttribute('role', 'option');
          option.dataset.itemId = item.id;
          const code = document.createElement('div');
          code.className = 'bom-suggestion-code';
          code.textContent = item.code;
          const name = document.createElement('div');
          name.className = 'bom-suggestion-name';
          name.textContent = item.name;
          option.append(code, name);
          suggestions.appendChild(option);
        });
        suggestions.classList.toggle('show', matches.length > 0);
        suggestions.setAttribute('aria-busy', 'false');
        });
      };
      input.addEventListener('input', function() {
        const idx = +this.dataset.idx;
        bomRows[idx].item_id = '';
        bomRows[idx].item_label = this.value;
        bomRows[idx].item_code = '';
        bomRows[idx].item_name = '';
        bomRows[idx].item_image = '';
        const selectedImage = this.parentElement.querySelector('.bom-selected-image');
        selectedImage.removeAttribute('src');
        selectedImage.style.display = 'none';
        syncBomData();
        showSuggestions(this.value);
      });
      input.addEventListener('focus', function() {
        showSuggestions(this.value);
      });
      suggestions.addEventListener('mousedown', function(event) {
        const option = event.target.closest('.bom-suggestion');
        if (!option) return;
        event.preventDefault();
        const idx = +input.dataset.idx;
        const item = itemsById.get(option.dataset.itemId);
        if (!item) return;
        input.value = item.label;
        bomRows[idx].item_id = item.id;
        bomRows[idx].item_label = item.label;
        bomRows[idx].item_code = item.code;
        bomRows[idx].item_name = item.name;
        bomRows[idx].item_image = item.image || '';
        const selectedImage = input.parentElement.querySelector('.bom-selected-image');
        selectedImage.alt = item.name;
        if (item.image) {
          selectedImage.src = item.image;
          selectedImage.style.display = '';
        } else {
          selectedImage.removeAttribute('src');
          selectedImage.style.display = 'none';
        }
        suggestions.classList.remove('show');
        syncBomData();
      });
    });
    bomContainer.querySelectorAll('.bom-qty-input').forEach(inp => {
      inp.addEventListener('input', function() {
        const idx = +this.dataset.idx;
        bomRows[idx].quantity = parseFloat(this.value) || 0;
        if (bomQuantityTotal) bomQuantityTotal.textContent = bomRows.filter(row => row.item_id)
          .reduce((total, row) => total + (Number(row.quantity) || 0), 0).toFixed(2);
        syncBomData();
      });
    });
    bomContainer.querySelectorAll('.bom-row-remove').forEach(btn => {
      btn.addEventListener('click', function() {
        const idx = +this.dataset.idx;
        if (bomRows[idx]?.item_id) {
          const passcode = window.prompt('Enter the 4-digit delete passcode to remove this BOM item:');
          if (passcode === null) return;
          if (!/^\d{4}$/.test(passcode)) {
            window.alert('Enter exactly 4 digits. The BOM item was not removed.');
            return;
          }
          let passcodeInput = machineForm.querySelector('input[name="delete_passcode"]');
          if (!passcodeInput) {
            passcodeInput = document.createElement('input');
            passcodeInput.type = 'hidden';
            passcodeInput.name = 'delete_passcode';
            machineForm.appendChild(passcodeInput);
          }
          passcodeInput.value = passcode;
        }
        const focusIndex = [...bomContainer.querySelectorAll('.bom-row-remove')].indexOf(this);
        const scrollX = window.scrollX;
        const scrollY = window.scrollY;
        captureVisibleBomEdits();
        bomRows.splice(idx, 1);
        renderRows();
        syncBomData();
        window.requestAnimationFrame(() => {
          const removeButtons = bomContainer.querySelectorAll('.bom-row-remove');
          const nextFocus = removeButtons[Math.min(focusIndex, removeButtons.length - 1)] || addBomBtn;
          nextFocus.focus({ preventScroll: true });
          window.scrollTo(scrollX, scrollY);
        });
      });
    });
    };

    if (showLoading) {
      bomContainer.innerHTML = '<tr><td colspan="4" role="status" style="padding:20px;text-align:center;color:var(--sgi-text-muted);"><span class="spinner-border spinner-border-sm" aria-hidden="true"></span> Loading BOM items…</td></tr>';
      window.requestAnimationFrame(render);
    } else {
      render();
    }
  }

  document.addEventListener('click', function(event) {
    if (!event.target.closest('.bom-autocomplete')) {
      bomContainer.querySelectorAll('.bom-suggestions').forEach(list => list.classList.remove('show'));
    }
  });

  function syncBomData() {
    bomDataInput.value = JSON.stringify(bomRows);
  }

  addBomBtn.addEventListener('click', function() {
    captureVisibleBomEdits();
    if (bomSearchInput) bomSearchInput.value = '';
    bomSearchQuery = '';
    bomRows.unshift({ item_id: '', item_code: '', item_name: '', quantity: 1 });
    bomCurrentPage = 1;
    renderRows();
    syncBomData();
  });

  openBulkImportBtn?.addEventListener('click', function() {
    if (bulkStatus) bulkStatus.textContent = '';
    bulkImportDialog?.showModal();
    bulkPrefixInput?.focus();
  });
  closeBulkImportBtn?.addEventListener('click', function() {
    bulkImportDialog?.close();
  });

  bulkImportBtn?.addEventListener('click', function() {
    const prefix = bulkPrefixInput?.value.trim() || '';
    const quantity = Number(bulkQuantityInput?.value);
    if (!prefix) {
      bulkStatus.textContent = 'Enter an item code prefix first.';
      bulkPrefixInput?.focus();
      return;
    }
    if (!Number.isFinite(quantity) || quantity <= 0) {
      bulkStatus.textContent = 'Enter a default quantity greater than zero.';
      bulkQuantityInput?.focus();
      return;
    }

    setMachineBusy('Adding matching BOM items…', true);
    window.requestAnimationFrame(() => {
      captureVisibleBomEdits();
      const existingIds = new Set(bomRows.map(row => String(row.item_id)).filter(Boolean));
      const matches = items.filter(item => item.code.startsWith(prefix)).map(item => itemsById.get(String(item.id)));
      const newItems = matches.filter(item => !existingIds.has(String(item.id)));
      if (newItems.length) {
        if (bomSearchInput) bomSearchInput.value = '';
        bomSearchQuery = '';
      }
      bomRows.unshift(...newItems.map(item => ({
        item_id: item.id,
        item_code: item.code,
        item_name: item.name,
        item_image: item.image || '',
        item_label: item.label,
        quantity,
      })));
      if (newItems.length) {
        bomCurrentPage = 1;
      }

      bulkStatus.textContent = matches.length === 0
        ? `No active items found with code prefix “${prefix}”.`
        : `${newItems.length} item${newItems.length === 1 ? '' : 's'} added${matches.length > newItems.length ? `; ${matches.length - newItems.length} already in the BOM skipped` : ''}.`;
      renderRows(true);
      syncBomData();
      setMachineBusy('', false);
      if (matches.length > 0) bulkImportDialog?.close();
    });
  });

  renderRows();
  syncBomData();
}


// ---- Item search for stock move ----
function filterBatchSelector(value) {
  const rows = document.querySelectorAll('.batch-option-row');
  rows.forEach(row => {
    const text = row.textContent.toLowerCase();
    row.style.display = text.includes(value.toLowerCase()) ? '' : 'none';
  });
}

// ---- Export Table to Excel (CSV) ----
function exportTableToExcel(tableId, filename) {
  const table = document.getElementById(tableId);
  if (!table) return;

  let csv = [];
  const expandMovement = Boolean(table.querySelector('tbody .history-party'));
  const rows = table.querySelectorAll('tr');

  for (let i = 0; i < rows.length; i++) {
    let cols = [...rows[i].querySelectorAll('td, th')];
    let values = cols.map(cell => cell.innerText.replace(/(\r\n|\n|\r)/gm, ' ').replace(/\s+/g, ' ').trim());

    if (expandMovement && rows[i].closest('thead')) {
      const fromIndex = cols.findIndex(cell => cell.classList.contains('history-from-cell'));
      const arrowIndex = cols.findIndex(cell => cell.classList.contains('history-flow-arrow'));
      const toIndex = cols.findIndex(cell => cell.classList.contains('history-to-cell'));
      if (fromIndex >= 0 && arrowIndex >= 0 && toIndex >= 0) {
        values.splice(fromIndex, toIndex - fromIndex + 1, 'From Process', 'To Process');
        const priceIndex = values.findIndex(value => value.toLowerCase() === 'price');
        if (priceIndex >= 0) values.splice(priceIndex + 1, 0, 'From Assignee', 'To Assignee');
      }
    } else if (expandMovement && rows[i].closest('tbody')) {
      const fromIndex = cols.findIndex(cell => cell.classList.contains('history-from-cell'));
      const arrowIndex = cols.findIndex(cell => cell.classList.contains('history-flow-arrow'));
      const toIndex = cols.findIndex(cell => cell.classList.contains('history-to-cell'));
      if (fromIndex >= 0 && arrowIndex >= 0 && toIndex >= 0) {
        const partyValues = cell => [...cell.querySelectorAll('.history-party > span')].map(part => {
          const label = part.querySelector('small');
          return [...part.childNodes].filter(node => node !== label).map(node => node.textContent).join('').trim();
        });
        const fromValues = partyValues(cols[fromIndex]);
        const toValues = partyValues(cols[toIndex]);
        const processFrom = fromValues[0] || '—';
        const assigneeFrom = fromValues[1] || '—';
        const processTo = toValues[0] || '—';
        const assigneeTo = toValues[1] || '—';
        values.splice(fromIndex, toIndex - fromIndex + 1, processFrom, processTo);
        // Keep the original columns in their order, inserting assignees after Price.
        const priceIndex = values.findIndex(value => value.toLowerCase() === 'price');
        values.splice(priceIndex >= 0 ? priceIndex + 1 : fromIndex + 2, 0, assigneeFrom, assigneeTo);
      }
    }

    const row = [];
    for (let j = 0; j < values.length; j++) {
      let data = values[j].replace(/"/g, '""');
      data = '"' + data + '"';
      row.push(data);
    }
    csv.push(row.join(','));
  }

  const csvFile = new Blob([csv.join('\n')], { type: 'text/csv' });
  const downloadLink = document.createElement('a');
  downloadLink.download = filename + '.csv';
  downloadLink.href = window.URL.createObjectURL(csvFile);
  downloadLink.style.display = 'none';
  document.body.appendChild(downloadLink);
  downloadLink.click();
  document.body.removeChild(downloadLink);
  window.setTimeout(() => window.URL.revokeObjectURL(downloadLink.href), 1000);
}

document.addEventListener('click', async function(event) {
  const pdfButton = event.target.closest('[data-export-pdf]');
  if (pdfButton) {
    const table = document.getElementById(pdfButton.dataset.tableId);
    if (!table) { window.alert('The table could not be found.'); return; }
    const exportImages = [...table.querySelectorAll('img.history-export-image, img.item-image-thumb')];
    const exportImageData = new Map();
    const preloadPlanningImages = pdfButton.dataset.pdfLayout === 'planning';
    await Promise.all(exportImages.map(image => new Promise(resolve => {
      const source = image.currentSrc || image.src;
      if (!source) { resolve(); return; }
      const encode = loadedImage => {
        try {
          const canvas = document.createElement('canvas');
          const imageSize = preloadPlanningImages ? 56 : 72;
          canvas.width = imageSize; canvas.height = imageSize;
          canvas.getContext('2d').drawImage(loadedImage, 0, 0, imageSize, imageSize);
          exportImageData.set(image, canvas.toDataURL('image/jpeg', preloadPlanningImages ? 0.72 : 0.78));
        } catch (_) {}
        resolve();
      };
      if (image.complete && image.naturalWidth) { encode(image); return; }

      if (!preloadPlanningImages) {
        image.loading = 'eager';
        image.addEventListener('load', () => encode(image), { once: true });
        image.addEventListener('error', resolve, { once: true });
        window.setTimeout(resolve, 2000);
        return;
      }

      // Use a separate eager image so lazy/off-screen thumbnails are reliably
      // decoded before the export rows are serialized.
      const loader = new Image();
      let settled = false;
      const finish = loadedImage => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timeout);
        if (loadedImage?.naturalWidth) encode(loadedImage);
        else resolve();
      };
      const timeout = window.setTimeout(() => finish(null), 12000);
      loader.onload = () => finish(loader);
      loader.onerror = () => finish(null);
      loader.src = source;
    })));
    const headerRow = table.querySelector('thead tr');
    const headers = [...(headerRow?.querySelectorAll('th,td') || [])].map(cell => cell.innerText.trim());
    const rows = [...table.querySelectorAll('tbody tr')].map(row => [...row.querySelectorAll('th,td')].map(cell => {
      const value = cell.innerText.trim();
      const image = cell.querySelector('img.history-export-image, img.item-image-thumb');
      if (image && exportImageData.has(image)) return { text: value, image: exportImageData.get(image) };
      if (value) return value;
      return [...cell.querySelectorAll('img[alt]')].map(image => image.alt).filter(Boolean).join(' ');
    }));
    table.querySelectorAll('tfoot tr').forEach(row => rows.push([...row.querySelectorAll('th,td')].map(cell => cell.innerText.trim())));
    const token = pdfButton.closest('.export-menu')?.nextElementSibling?.querySelector('[name=csrfmiddlewaretoken]')?.value
      || document.querySelector('[name=csrfmiddlewaretoken]')?.value;
    pdfButton.disabled = true;
    try {
      const response = await fetch(pdfButton.dataset.pdfUrl, {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token || '' },
        body: JSON.stringify({ headers, rows, title: pdfButton.dataset.title, filename: pdfButton.dataset.filename, layout: pdfButton.dataset.pdfLayout }),
      });
      if (!response.ok) {
        let message = 'PDF export failed.';
        try { message = (await response.json()).error || message; } catch (_) {}
        throw new Error(message);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url; link.download = `${pdfButton.dataset.filename || 'export'}.pdf`;
      document.body.appendChild(link); link.click(); link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      window.alert(error.message || 'PDF export failed.');
    } finally {
      pdfButton.disabled = false;
      pdfButton.closest('details')?.removeAttribute('open');
    }
    return;
  }

  if (!event.target.closest('.export-menu')) {
    document.querySelectorAll('.export-menu[open]').forEach(menu => menu.removeAttribute('open'));
  }
});

document.addEventListener('toggle', function(event) {
  if (event.target.matches('.export-menu[open]')) {
    document.querySelectorAll('.export-menu[open]').forEach(menu => { if (menu !== event.target) menu.removeAttribute('open'); });
    const summary = event.target.querySelector('summary');
    const options = event.target.querySelector('.export-menu-options');
    if (summary && options) {
      requestAnimationFrame(() => {
        const rect = summary.getBoundingClientRect();
        const menuRect = options.getBoundingClientRect();
        const left = Math.max(8, Math.min(rect.right - menuRect.width, window.innerWidth - menuRect.width - 8));
        const below = rect.bottom + 6;
        const top = below + menuRect.height <= window.innerHeight - 8 ? below : Math.max(8, rect.top - menuRect.height - 6);
        options.style.left = `${left}px`;
        options.style.top = `${top}px`;
      });
    }
  }
}, true);

