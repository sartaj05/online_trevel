const navToggle = document.querySelector('.nav-toggle');
const siteNav = document.querySelector('#site-nav');

const localServiceWorkerHost = ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);
if ('serviceWorker' in navigator && (window.location.protocol === 'https:' || localServiceWorkerHost)) {
  navigator.serviceWorker.register('/static/sw.js').catch(() => { /* Offline enhancement is optional. */ });
}

const toast = document.querySelector('#toast');
let toastTimer;
function showToast(message) {
  if (!toast) return;
  toast.textContent = message;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, 2600);
}

function fetchWithTimeout(url, options = {}, timeoutMs = 8000) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  return fetch(url, { ...options, signal: controller.signal }).finally(() => window.clearTimeout(timer));
}

function readLocalStorage(key, fallback = '') {
  try { return window.localStorage.getItem(key) ?? fallback; } catch { return fallback; }
}
function writeLocalStorage(key, value) {
  try { window.localStorage.setItem(key, value); } catch { /* Persistence is optional. */ }
}
function removeLocalStorage(key) {
  try { window.localStorage.removeItem(key); } catch { /* Persistence is optional. */ }
}
function readSessionStorage(key, fallback = '') {
  try { return window.sessionStorage.getItem(key) ?? fallback; } catch { return fallback; }
}
function writeSessionStorage(key, value) {
  try { window.sessionStorage.setItem(key, value); } catch { /* Persistence is optional. */ }
}
function removeSessionStorage(key) {
  try { window.sessionStorage.removeItem(key); } catch { /* Persistence is optional. */ }
}

document.querySelectorAll('img').forEach((image) => {
  image.addEventListener('error', () => {
    image.classList.add('image-fallback');
    image.alt = `${image.alt || 'Travel'} image unavailable`;
  }, { once: true });
});

const backToTop = document.querySelector('#back-to-top');
window.addEventListener('scroll', () => { backToTop?.classList.toggle('is-visible', window.scrollY > 500); }, { passive: true });
backToTop?.addEventListener('click', () => window.scrollTo({ top: 0, behavior: 'smooth' }));

const themeToggle = document.querySelector('#theme-toggle');
const savedTheme = readLocalStorage('roamly-theme');
if (savedTheme === 'dark') document.documentElement.dataset.theme = 'dark';
if (themeToggle) {
  const syncThemeButton = () => {
    const dark = document.documentElement.dataset.theme === 'dark';
    themeToggle.textContent = dark ? '☀' : '☾';
    themeToggle.setAttribute('aria-pressed', String(dark));
    themeToggle.setAttribute('aria-label', dark ? 'Switch to light theme' : 'Switch to dark theme');
  };
  syncThemeButton();
  themeToggle.addEventListener('click', () => {
    const dark = document.documentElement.dataset.theme === 'dark';
    document.documentElement.dataset.theme = dark ? 'light' : 'dark';
    writeLocalStorage('roamly-theme', dark ? 'light' : 'dark');
    syncThemeButton();
  });
}

if (navToggle && siteNav) {
  const closeNav = (restoreFocus = false) => {
    navToggle.setAttribute('aria-expanded', 'false');
    siteNav.classList.remove('is-open');
    document.body.classList.remove('nav-open');
    if (restoreFocus) navToggle.focus();
  };
  navToggle.addEventListener('click', () => {
    const isOpen = navToggle.getAttribute('aria-expanded') === 'true';
    navToggle.setAttribute('aria-expanded', String(!isOpen));
    siteNav.classList.toggle('is-open', !isOpen);
    document.body.classList.toggle('nav-open', !isOpen);
  });
  siteNav.querySelectorAll('a').forEach((link) => link.addEventListener('click', closeNav));
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape' && siteNav.classList.contains('is-open')) closeNav(true); });
  document.addEventListener('click', (event) => {
    if (siteNav.classList.contains('is-open') && !siteNav.contains(event.target) && !navToggle.contains(event.target)) closeNav(true);
  });
}

const searchInput = document.querySelector('#destination-search');
const categorySelect = document.querySelector('#destination-category');
const sortSelect = document.querySelector('#destination-sort');
const budgetFilter = document.querySelector('#budget-filter');
const budgetValue = document.querySelector('#budget-value');
const cards = [...document.querySelectorAll('.searchable-card')];
const resultsCount = document.querySelector('#results-count');
const emptyState = document.querySelector('#empty-state');
const destinationSafetyAlert = document.querySelector('#destination-safety-alert');
let destinationNewsSearchRequestId = 0;

function formatNewsDate(value) {
  if (!value) return '';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(parsed);
}

function clearDestinationSafetyAlert() {
  if (!destinationSafetyAlert) return;
  destinationSafetyAlert.hidden = true;
  destinationSafetyAlert.replaceChildren();
}

function renderDestinationSafetyAlert(payload) {
  if (!destinationSafetyAlert || !payload?.configured) {
    clearDestinationSafetyAlert();
    return;
  }
  destinationSafetyAlert.hidden = false;
  destinationSafetyAlert.className = `safety-alert safety-${payload.safety_status || 'unknown'}`;
  destinationSafetyAlert.replaceChildren();
  const heading = document.createElement('strong');
  heading.textContent = `${payload.destination || payload.query}: ${payload.safety_label}`;
  const notice = document.createElement('p');
  notice.textContent = payload.safety_notice;
  destinationSafetyAlert.append(heading, notice);
  if (payload.items?.length) {
    const list = document.createElement('ul');
    list.className = 'news-search-list';
    payload.items.slice(0, 3).forEach((item) => {
      const row = document.createElement('li');
      const link = document.createElement('a');
      link.href = item.url;
      link.target = '_blank';
      link.rel = 'noreferrer';
      link.textContent = item.title;
      const meta = document.createElement('small');
      meta.textContent = `${item.source}${item.published_at ? ` · ${formatNewsDate(item.published_at)}` : ''}`;
      row.append(link, meta);
      list.appendChild(row);
    });
    destinationSafetyAlert.appendChild(list);
  }
}

async function loadDestinationNewsSearch(query) {
  const normalized = query.trim();
  if (!destinationSafetyAlert || normalized.length < 3) {
    clearDestinationSafetyAlert();
    return;
  }
  const requestId = ++destinationNewsSearchRequestId;
  try {
    const response = await fetchWithTimeout(`/api/v2/news/search?q=${encodeURIComponent(normalized)}`);
    if (!response.ok) throw new Error('news unavailable');
    const payload = await response.json();
    if (requestId === destinationNewsSearchRequestId) renderDestinationSafetyAlert(payload);
  } catch {
    if (requestId === destinationNewsSearchRequestId) clearDestinationSafetyAlert();
  }
}

function filterDestinations() {
  if (!cards.length) return;
  const search = (searchInput?.value || '').trim().toLowerCase();
  const category = categorySelect?.value || 'all';
  const budget = Number(budgetFilter?.value || 30000);
  let visible = 0;

  cards.forEach((card) => {
    const matchesSearch = card.dataset.search.includes(search);
    const matchesCategory = category === 'all' || card.dataset.category === category;
    const matchesBudget = Number(card.dataset.price || 0) <= budget;
    const shouldShow = matchesSearch && matchesCategory && matchesBudget;
    card.hidden = !shouldShow;
    if (shouldShow) visible += 1;
  });

  if (resultsCount) resultsCount.textContent = `${visible} destination${visible === 1 ? '' : 's'}`;
  if (emptyState) emptyState.hidden = visible !== 0;
}

const destinationFiltersKey = 'roamly-destination-filters';
if (budgetFilter) {
  fetchWithTimeout('/api/v2/destination-filters')
    .then((response) => response.ok ? response.json() : Promise.reject(new Error('filter metadata unavailable')))
    .then((metadata) => {
      const minimum = Number(metadata.min_price);
      const maximum = Number(metadata.max_price);
      if (!Number.isFinite(minimum) || !Number.isFinite(maximum) || minimum > maximum) return;
      budgetFilter.min = String(minimum);
      budgetFilter.max = String(maximum);
      if (!new URLSearchParams(window.location.search).has('budget') && !readSessionStorage(destinationFiltersKey)) budgetFilter.value = String(maximum);
      if (budgetValue) budgetValue.textContent = Number(budgetFilter.value).toLocaleString('en-IN');
      filterDestinations();
    })
    .catch(() => { /* Server-rendered filter bounds remain the fallback. */ });
}
function persistDestinationFilters() {
  writeSessionStorage(destinationFiltersKey, JSON.stringify({ search: searchInput?.value || '', category: categorySelect?.value || 'all', budget: budgetFilter?.value || '30000' }));
}
function syncFilterUrl() {
  const params = new URLSearchParams(window.location.search);
  if (searchInput?.value) params.set('q', searchInput.value); else params.delete('q');
  if (categorySelect?.value && categorySelect.value !== 'all') params.set('category', categorySelect.value); else params.delete('category');
  if (budgetFilter?.value && budgetFilter.value !== '30000') params.set('budget', budgetFilter.value); else params.delete('budget');
  history.replaceState({}, '', `${window.location.pathname}?${params.toString()}`.replace(/\?$/, ''));
}
searchInput?.addEventListener('input', () => {
  persistDestinationFilters();
  syncFilterUrl();
  filterDestinations();
  window.clearTimeout(window.destinationNewsSearchTimer);
  window.destinationNewsSearchTimer = window.setTimeout(() => loadDestinationNewsSearch(searchInput.value), 500);
});
categorySelect?.addEventListener('change', () => { persistDestinationFilters(); syncFilterUrl(); filterDestinations(); });
document.querySelectorAll('[data-category-chip]').forEach((chip) => chip.addEventListener('click', () => {
  if (categorySelect) categorySelect.value = chip.dataset.categoryChip;
  document.querySelectorAll('[data-category-chip]').forEach((item) => item.classList.toggle('is-active', item === chip));
  persistDestinationFilters(); syncFilterUrl(); filterDestinations();
}));
budgetFilter?.addEventListener('input', () => { if (budgetValue) budgetValue.textContent = Number(budgetFilter.value).toLocaleString('en-IN'); persistDestinationFilters(); syncFilterUrl(); filterDestinations(); });
sortSelect?.addEventListener('change', () => { window.location.href = `/destinations?sort=${encodeURIComponent(sortSelect.value)}`; });
try {
  const savedFilters = JSON.parse(readSessionStorage(destinationFiltersKey, '{}'));
  if (searchInput && savedFilters.search) searchInput.value = savedFilters.search;
  if (categorySelect && savedFilters.category) categorySelect.value = savedFilters.category;
  if (budgetFilter && savedFilters.budget) budgetFilter.value = savedFilters.budget;
} catch { /* Ignore unavailable session storage. */ }
const urlFilters = new URLSearchParams(window.location.search);
if (searchInput && urlFilters.get('q')) searchInput.value = urlFilters.get('q');
if (categorySelect && urlFilters.get('category')) categorySelect.value = urlFilters.get('category');
if (budgetFilter && urlFilters.get('budget')) budgetFilter.value = urlFilters.get('budget');
if (budgetFilter && budgetValue) budgetValue.textContent = Number(budgetFilter.value).toLocaleString('en-IN');
filterDestinations();
if (searchInput?.value) loadDestinationNewsSearch(searchInput.value);
document.querySelector('#clear-filters')?.addEventListener('click', () => {
  if (searchInput) searchInput.value = '';
  if (categorySelect) categorySelect.value = 'all';
  if (budgetFilter) budgetFilter.value = '30000';
  if (budgetValue) budgetValue.textContent = '30,000';
  removeSessionStorage(destinationFiltersKey);
  syncFilterUrl();
  filterDestinations();
  clearDestinationSafetyAlert();
});

const compareToggles = [...document.querySelectorAll('.compare-toggle')];
const compareStorageKey = 'roamly-compare-selection';
let persistedCompare = [];
try { persistedCompare = JSON.parse(readSessionStorage(compareStorageKey, '[]')); } catch { persistedCompare = []; }
compareToggles.forEach((toggle) => { toggle.checked = persistedCompare.includes(toggle.dataset.compareId); });
compareToggles.forEach((toggle) => toggle.addEventListener('change', () => {
  const selected = compareToggles.filter((item) => item.checked);
  if (selected.length > 3) { toggle.checked = false; showToast('Compare up to three destinations.'); return; }
  writeSessionStorage(compareStorageKey, JSON.stringify(selected.map((item) => item.dataset.compareId)));
  document.querySelector('#compare-count')?.replaceChildren(document.createTextNode(selected.length));
  document.querySelector('#compare-bar')?.classList.toggle('is-visible', selected.length > 0);
}));
if (compareToggles.some((toggle) => toggle.checked)) {
  document.querySelector('#compare-count')?.replaceChildren(document.createTextNode(compareToggles.filter((toggle) => toggle.checked).length));
  document.querySelector('#compare-bar')?.classList.add('is-visible');
}
const comparePanel = document.querySelector('#compare-panel');
const compareContent = document.querySelector('#compare-content');
const compareClose = document.querySelector('#close-compare');
let compareTrigger;
function createCompareItem(item) {
  const article = document.createElement('article');
  article.className = 'compare-item';
  const state = document.createElement('p');
  state.className = 'eyebrow';
  state.textContent = item.dataset.compareState;
  const title = document.createElement('h3');
  title.textContent = item.dataset.compareName;
  const price = document.createElement('strong');
  price.textContent = `₹${Number(item.dataset.comparePrice).toLocaleString('en-IN')}`;
  const duration = document.createElement('span');
  duration.textContent = item.dataset.compareDuration;
  const link = document.createElement('a');
  link.href = `/destinations/${encodeURIComponent(item.dataset.compareId)}`;
  link.textContent = 'View details →';
  article.append(state, title, price, duration, link);
  return article;
}
document.querySelector('#open-compare')?.addEventListener('click', (event) => {
  const selected = compareToggles.filter((item) => item.checked);
  compareContent?.replaceChildren(...selected.map(createCompareItem));
  compareTrigger = event.currentTarget;
  comparePanel.hidden = false;
  compareClose?.focus();
});
function closeComparePanel() {
  if (!comparePanel) return;
  comparePanel.hidden = true;
  if (compareTrigger && document.contains(compareTrigger)) compareTrigger.focus();
  compareTrigger = null;
}
compareClose?.addEventListener('click', closeComparePanel);
comparePanel?.addEventListener('click', (event) => { if (event.target === comparePanel) closeComparePanel(); });
document.addEventListener('keydown', (event) => {
  if (!comparePanel || comparePanel.hidden) return;
  if (event.key === 'Escape') closeComparePanel();
  if (event.key === 'Tab') {
    event.preventDefault();
    compareClose?.focus();
  }
});

const bookingDestination = document.querySelector('#booking-destination');
const bookingTravelers = document.querySelector('#booking-travelers');
const bookingEstimate = document.querySelector('#booking-estimate');
let bookingQuoteController;

async function updateBookingEstimate() {
  if (!bookingDestination || !bookingTravelers || !bookingEstimate) return;
  const selected = bookingDestination.options[bookingDestination.selectedIndex];
  const price = Number(selected?.dataset.price || 0);
  const travelers = Number(bookingTravelers.value || 0);
  if (!price || !travelers || !selected?.value) {
    bookingEstimate.textContent = 'Select a destination to see an estimated starting total.';
    return;
  }
  bookingQuoteController?.abort();
  bookingQuoteController = new AbortController();
  bookingEstimate.textContent = 'Calculating the latest estimate…';
  try {
    const response = await fetch(`/api/v2/booking-quote?destination_id=${encodeURIComponent(selected.value)}&travelers=${encodeURIComponent(travelers)}`, { signal: bookingQuoteController.signal });
    if (!response.ok) throw new Error('quote unavailable');
    const quote = await response.json();
    bookingEstimate.textContent = `Estimated starting total: ₹${Number(quote.total).toLocaleString('en-IN')} for ${quote.travelers} traveller${quote.travelers === 1 ? '' : 's'}.`;
  } catch (error) {
    if (error.name === 'AbortError') return;
    bookingEstimate.textContent = `Estimated starting total: ₹${(price * travelers).toLocaleString('en-IN')} for ${travelers} traveller${travelers === 1 ? '' : 's'}.`;
  }
}

bookingDestination?.addEventListener('change', updateBookingEstimate);
bookingTravelers?.addEventListener('input', updateBookingEstimate);
updateBookingEstimate();

const destinationPicker = document.querySelector('[data-destination-picker]');
const destinationSearchInput = document.querySelector('#destination-search-input');
const destinationSuggestions = document.querySelector('#destination-suggestions');
const destinationSuggestionStatus = document.querySelector('#destination-suggestion-status');
let destinationSearchTimer;
let activeDestinationIndex = -1;

function localDestinationSuggestions(query) {
  const normalized = query.trim().toLowerCase();
  return Array.from(bookingDestination?.options || [])
    .filter((option) => option.value && (!normalized || option.textContent.toLowerCase().includes(normalized)))
    .slice(0, 8)
    .map((option) => ({
      id: Number(option.value),
      name: option.dataset.name || option.textContent.split(' · ')[0],
      state: option.dataset.state || '',
      price: Number(option.dataset.price || 0),
    }));
}

function renderDestinationSuggestions(items) {
  if (!destinationSuggestions || !destinationSearchInput) return;
  activeDestinationIndex = -1;
  destinationSuggestions.replaceChildren();
  if (!items.length) {
    const empty = document.createElement('p');
    empty.className = 'destination-suggestions-empty';
    empty.textContent = 'No destinations found. Try another place.';
    destinationSuggestions.appendChild(empty);
    if (destinationSuggestionStatus) destinationSuggestionStatus.textContent = 'No destinations found.';
  } else {
    items.forEach((item) => {
      const option = document.createElement('button');
      option.type = 'button';
      option.className = 'destination-suggestion';
      option.setAttribute('role', 'option');
      option.dataset.destinationId = item.id;
      const name = document.createElement('strong');
      name.textContent = item.name;
      const state = document.createElement('span');
      state.textContent = `${item.state} · ₹${Number(item.price || 0).toLocaleString('en-IN')}`;
      option.append(name, state);
      destinationSuggestions.appendChild(option);
    });
    if (destinationSuggestionStatus) {
      destinationSuggestionStatus.textContent = `${items.length} destination${items.length === 1 ? '' : 's'} available. Use the arrow keys to choose one.`;
    }
  }
  destinationSuggestions.hidden = false;
  destinationSearchInput.setAttribute('aria-expanded', 'true');
}

function setActiveDestinationSuggestion(index) {
  if (!destinationSuggestions) return;
  const options = Array.from(destinationSuggestions.querySelectorAll('[data-destination-id]'));
  if (!options.length) return;
  activeDestinationIndex = (index + options.length) % options.length;
  options.forEach((option, optionIndex) => {
    const active = optionIndex === activeDestinationIndex;
    option.classList.toggle('is-active', active);
    option.setAttribute('aria-selected', String(active));
  });
  options[activeDestinationIndex].scrollIntoView({ block: 'nearest' });
}

function closeDestinationSuggestions() {
  if (!destinationSuggestions || !destinationSearchInput) return;
  destinationSuggestions.hidden = true;
  destinationSearchInput.setAttribute('aria-expanded', 'false');
}

function selectDestination(id) {
  if (!bookingDestination || !destinationSearchInput) return;
  bookingDestination.value = String(id);
  const option = bookingDestination.options[bookingDestination.selectedIndex];
  destinationSearchInput.value = option?.dataset.name || option?.textContent || '';
  if (destinationSuggestionStatus && option) destinationSuggestionStatus.textContent = `Selected ${option.dataset.name || option.textContent}.`;
  closeDestinationSuggestions();
  updateBookingEstimate();
}

async function loadDestinationSuggestions(query) {
  try {
    const response = await fetch(`/api/v2/destination-suggestions?q=${encodeURIComponent(query)}`);
    if (!response.ok) throw new Error('suggestions unavailable');
    const payload = await response.json();
    renderDestinationSuggestions(payload.items || []);
  } catch {
    renderDestinationSuggestions(localDestinationSuggestions(query));
  }
}

if (destinationPicker && destinationSearchInput && destinationSuggestions) {
  destinationPicker.classList.add('is-enhanced');
  const selectedOption = bookingDestination?.options[bookingDestination.selectedIndex];
  if (selectedOption?.value) destinationSearchInput.value = selectedOption.dataset.name || selectedOption.textContent;
  destinationSearchInput.addEventListener('input', () => {
    window.clearTimeout(destinationSearchTimer);
    destinationSearchTimer = window.setTimeout(() => loadDestinationSuggestions(destinationSearchInput.value), 120);
  });
  destinationSearchInput.addEventListener('focus', () => loadDestinationSuggestions(destinationSearchInput.value));
  destinationSearchInput.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      activeDestinationIndex = -1;
      closeDestinationSuggestions();
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActiveDestinationSuggestion(activeDestinationIndex + 1);
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActiveDestinationSuggestion(activeDestinationIndex - 1);
    }
    if (event.key === 'Enter' && activeDestinationIndex >= 0) {
      const option = destinationSuggestions.querySelectorAll('[data-destination-id]')[activeDestinationIndex];
      if (option) {
        event.preventDefault();
        selectDestination(option.dataset.destinationId);
      }
    }
  });
  destinationSuggestions.addEventListener('click', (event) => {
    const option = event.target.closest('[data-destination-id]');
    if (option) selectDestination(option.dataset.destinationId);
  });
  document.addEventListener('click', (event) => {
    if (!destinationPicker.contains(event.target)) closeDestinationSuggestions();
  });
}

if (bookingDestination) {
  fetch('/api/v1/booking-rules')
    .then((response) => response.ok ? response.json() : Promise.reject(new Error('rules unavailable')))
    .then((rules) => {
      const departure = document.querySelector('#booking-form')?.elements?.departure_date;
      if (departure) { departure.min = rules.min_departure; departure.max = rules.max_departure; }
      if (bookingTravelers && rules.max_travelers) bookingTravelers.max = rules.max_travelers;
    })
    .catch(() => { /* Server-rendered limits remain the fallback. */ });
}

const bookingNotes = document.querySelector('#booking-notes');
const bookingNotesCount = document.querySelector('#booking-notes-count');
function updateBookingNotesCount() {
  if (bookingNotes && bookingNotesCount) bookingNotesCount.textContent = `${bookingNotes.value.length} / 1000`;
}
bookingNotes?.addEventListener('input', updateBookingNotesCount);
updateBookingNotesCount();

const weatherCard = document.querySelector('[data-weather-card]');
const liveDestinationSlug = document.querySelector('[data-destination-slug]')?.dataset.destinationSlug;
const weatherLabels = { 0: 'Clear skies', 1: 'Mostly clear', 2: 'Partly cloudy', 3: 'Overcast', 45: 'Misty', 48: 'Misty', 51: 'Light drizzle', 53: 'Drizzle', 55: 'Heavy drizzle', 61: 'Light rain', 63: 'Rain', 65: 'Heavy rain', 71: 'Light snow', 73: 'Snow', 75: 'Heavy snow', 80: 'Rain showers', 81: 'Rain showers', 82: 'Heavy showers', 95: 'Thunderstorms' };

function providerFreshness(payload) {
  const status = document.createElement('small');
  status.className = 'provider-freshness';
  status.textContent = payload.stale ? 'Saved snapshot · provider temporarily unavailable' : payload.cached ? 'Updated from cache' : 'Live provider data';
  return status;
}

function renderWeather(payload) {
  if (!weatherCard) return;
  weatherCard.replaceChildren();
  const heading = document.createElement('p');
  heading.className = 'eyebrow';
  heading.textContent = `Destination weather · ${payload.timezone}`;
  const grid = document.createElement('div');
  grid.className = 'weather-grid';
  (payload.days || []).slice(0, 5).forEach((day) => {
    const item = document.createElement('article');
    item.className = 'weather-day';
    const date = document.createElement('strong');
    date.textContent = new Intl.DateTimeFormat(undefined, { weekday: 'short', day: 'numeric', month: 'short' }).format(new Date(`${day.date}T12:00:00`));
    const condition = document.createElement('span');
    condition.textContent = weatherLabels[day.weather_code] || 'Changing conditions';
    const temperature = document.createElement('b');
    temperature.textContent = `${Math.round(day.maximum_celsius ?? 0)}° / ${Math.round(day.minimum_celsius ?? 0)}°`;
    const rain = document.createElement('small');
    rain.textContent = `${day.precipitation_probability ?? 0}% rain chance`;
    item.append(date, condition, temperature, rain);
    grid.appendChild(item);
  });
  weatherCard.append(heading, providerFreshness(payload), grid);
}

const attractionsCard = document.querySelector('[data-attractions-card]');
const newsCard = document.querySelector('[data-news-card]');

function renderNews(payload) {
  if (!newsCard) return;
  newsCard.replaceChildren();
  const heading = document.createElement('p');
  heading.className = 'eyebrow';
  heading.textContent = 'Current local news';
  const status = document.createElement('strong');
  status.className = `news-status safety-${payload.safety_status || 'unknown'}`;
  status.textContent = payload.safety_label || 'Current safety news unavailable';
  const notice = document.createElement('p');
  notice.className = 'news-notice';
  notice.textContent = payload.safety_notice || 'Check official local guidance before travelling.';
  newsCard.append(heading, status, notice);
  if (payload.stale || payload.cached) newsCard.appendChild(providerFreshness(payload));
  const items = payload.items || [];
  if (!items.length) {
    const empty = document.createElement('p');
    empty.className = 'news-empty';
    empty.textContent = 'No recent headlines were available for this place.';
    newsCard.appendChild(empty);
    return;
  }
  const list = document.createElement('div');
  list.className = 'news-list';
  items.slice(0, 4).forEach((item) => {
    const row = document.createElement('article');
    row.className = 'news-row';
    const link = document.createElement('a');
    link.href = item.url;
    link.target = '_blank';
    link.rel = 'noreferrer';
    link.textContent = item.title;
    const meta = document.createElement('small');
    meta.textContent = `${item.source}${item.published_at ? ` · ${formatNewsDate(item.published_at)}` : ''}`;
    row.append(link, meta);
    list.appendChild(row);
  });
  newsCard.appendChild(list);
  const disclaimer = document.createElement('small');
  disclaimer.className = 'news-disclaimer';
  disclaimer.textContent = 'News signals are not official travel advice. Check local authorities before travelling.';
  newsCard.appendChild(disclaimer);
}

function renderNewsError() {
  if (!newsCard) return;
  newsCard.innerHTML = '<p class="eyebrow">Current local news</p><p>Current headlines are temporarily unavailable. Check official local guidance before travelling.</p>';
}

function loadDestinationNews() {
  if (!liveDestinationSlug || !newsCard) return Promise.reject(new Error('destination news unavailable'));
  return fetchWithTimeout(`/api/v2/destinations/${encodeURIComponent(liveDestinationSlug)}/news`)
    .then((response) => response.ok ? response.json() : Promise.reject(new Error('news unavailable')))
    .then(renderNews);
}

if (newsCard && liveDestinationSlug) loadDestinationNews().catch(renderNewsError);
function renderAttractions(payload) {
  if (!attractionsCard) return;
  attractionsCard.replaceChildren();
  const heading = document.createElement('p');
  heading.className = 'eyebrow';
  heading.textContent = 'Nearby highlights';
  attractionsCard.appendChild(heading);
  if (payload.configured) attractionsCard.appendChild(providerFreshness(payload));
  if (!payload.configured) {
    const message = document.createElement('p');
    message.textContent = 'Nearby places will appear when the optional attractions provider is enabled.';
    attractionsCard.appendChild(message);
    return;
  }
  if (!payload.items?.length) {
    const message = document.createElement('p');
    message.textContent = 'No nearby highlights are available right now.';
    attractionsCard.appendChild(message);
    return;
  }
  const list = document.createElement('div');
  list.className = 'attractions-list';
  payload.items.slice(0, 4).forEach((item) => {
    const row = document.createElement('article');
    row.className = 'attraction-row';
    const title = document.createElement('strong');
    title.textContent = item.name;
    const type = document.createElement('span');
    type.textContent = item.description.split(',').slice(0, 2).join(', ');
    row.append(title, type);
    if (item.source_url) {
      const link = document.createElement('a');
      link.href = item.source_url;
      link.target = '_blank';
      link.rel = 'noreferrer';
      link.textContent = 'Details ↗';
      row.appendChild(link);
    }
    list.appendChild(row);
  });
  attractionsCard.appendChild(list);
}

function renderInsights(payload) {
  if (payload.weather) {
    renderWeather(payload.weather);
  } else if (weatherCard) {
    weatherCard.innerHTML = '<p class="eyebrow">Destination weather</p><p>Live forecast is temporarily unavailable. Your trip request still works normally.</p>';
  }
  renderAttractions(payload.attractions || { configured: false, items: [] });
}

function renderInsightsError() {
  const retry = '<button type="button" class="insights-retry" data-retry-insights>Try again</button>';
  if (weatherCard) weatherCard.innerHTML = `<p class="eyebrow">Destination weather</p><p>Live insights are temporarily unavailable. Your trip request still works normally.</p>${retry}`;
  if (attractionsCard) attractionsCard.innerHTML = `<p class="eyebrow">Nearby highlights</p><p>Live insights are temporarily unavailable.</p>${retry}`;
}

function loadDestinationInsights() {
  if (!liveDestinationSlug) return Promise.reject(new Error('destination unavailable'));
  return fetch(`/api/v2/destinations/${encodeURIComponent(liveDestinationSlug)}/insights`)
    .then((response) => response.ok ? response.json() : Promise.reject(new Error('insights unavailable')))
    .then(renderInsights);
}

if ((weatherCard || attractionsCard) && liveDestinationSlug) {
  loadDestinationInsights().catch(renderInsightsError);
  document.addEventListener('click', (event) => {
    const retry = event.target.closest('[data-retry-insights]');
    if (!retry) return;
    retry.disabled = true;
    retry.textContent = 'Trying…';
    loadDestinationInsights()
      .catch(renderInsightsError)
      .finally(() => {
        if (retry.isConnected) {
          retry.disabled = false;
          retry.textContent = 'Try again';
        }
      });
  });
}

const contactMessage = document.querySelector('#contact-message');
const contactMessageCount = document.querySelector('#contact-message-count');
function updateContactMessageCount() {
  if (contactMessage && contactMessageCount) contactMessageCount.textContent = `${contactMessage.value.length} / 2000`;
}
contactMessage?.addEventListener('input', updateContactMessageCount);
updateContactMessageCount();

const bookingForm = document.querySelector('#booking-form');
const bookingDraftKey = 'roamly-booking-draft';
if (bookingForm) {
  const phoneInput = bookingForm.elements.phone;
  phoneInput?.addEventListener('input', () => {
    const prefix = phoneInput.value.trim().startsWith('+91') ? '+91 ' : '';
    const digits = phoneInput.value.replace(/\D/g, '').replace(/^91/, '').slice(0, 10);
    phoneInput.value = `${prefix}${digits.replace(/(\d{5})(\d{0,5})/, '$1 $2')}`.trim();
  });
  try {
    const draft = JSON.parse(readLocalStorage(bookingDraftKey, '{}'));
    Object.entries(draft).forEach(([name, value]) => { if (bookingForm.elements[name] && !bookingForm.elements[name].value) bookingForm.elements[name].value = value; });
  } catch { /* Ignore malformed draft data. */ }
  bookingForm.addEventListener('input', () => {
    const draft = {};
    ['destination_id', 'full_name', 'email', 'phone', 'travelers', 'departure_date', 'notes'].forEach((name) => { if (bookingForm.elements[name]) draft[name] = bookingForm.elements[name].value; });
    writeLocalStorage(bookingDraftKey, JSON.stringify(draft));
  });
  bookingForm.addEventListener('submit', (event) => { if (!event.defaultPrevented) removeLocalStorage(bookingDraftKey); });
}
bookingForm?.addEventListener('submit', (event) => {
  bookingForm.querySelectorAll('.client-form-error').forEach((error) => error.remove());
  bookingForm.querySelectorAll('[aria-invalid="true"]').forEach((field) => field.removeAttribute('aria-invalid'));
  const email = bookingForm.elements.email;
  const phone = bookingForm.elements.phone;
  const travelers = Number(bookingForm.elements.travelers.value);
  const departure = bookingForm.elements.departure_date;
  const errors = [];
  if (!bookingForm.elements.destination_id.value) errors.push([bookingForm.elements.destination_id, 'Choose a destination.']);
  if (bookingForm.elements.full_name.value.trim().length < 2) errors.push([bookingForm.elements.full_name, 'Enter your full name.']);
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.value.trim())) errors.push([email, 'Enter a valid email address.']);
  if (!/^[+()\-\s\d]{7,20}$/.test(phone.value.trim())) errors.push([phone, 'Enter a valid phone number.']);
  if (!Number.isInteger(travelers) || travelers < 1 || travelers > 20) errors.push([bookingForm.elements.travelers, 'Travellers must be between 1 and 20.']);
  if (!departure.value) errors.push([departure, 'Choose a departure date.']);
  else {
    const selectedDate = new Date(`${departure.value}T00:00:00`);
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const latest = new Date(today);
    latest.setDate(latest.getDate() + 365);
    if (selectedDate < today) errors.push([departure, 'Departure date cannot be in the past.']);
    if (selectedDate > latest) errors.push([departure, 'Choose a date within the next year.']);
  }
  if (errors.length) {
    event.preventDefault();
    errors.forEach(([field, message]) => {
      field.setAttribute('aria-invalid', 'true');
      const error = document.createElement('small');
      error.className = 'client-form-error';
      error.textContent = message;
      field.parentElement.appendChild(error);
    });
    errors[0][0].focus();
  } else {
    const submitButton = bookingForm.querySelector('button[type="submit"]');
    if (submitButton) {
      submitButton.disabled = true;
      submitButton.classList.add('is-loading');
      submitButton.innerHTML = 'Sending request…';
    }
  }
});

const reviewRating = document.querySelector('#review-rating');
const starChoices = [...document.querySelectorAll('.star-choice')];
starChoices.forEach((star) => star.addEventListener('click', () => {
  const selected = Number(star.dataset.rating);
  reviewRating.value = selected;
  starChoices.forEach((item) => item.classList.toggle('is-selected', Number(item.dataset.rating) <= selected));
}));

document.querySelectorAll('.review-helpful').forEach((button) => {
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      const response = await fetch(`/api/v2/reviews/${button.dataset.reviewId}/helpful`, { method: 'POST' });
      if (!response.ok) throw new Error('vote failed');
      const data = await response.json();
      button.querySelector('.review-helpful-count').textContent = data.helpful_count;
      button.classList.add('is-voted');
      button.querySelector('span').textContent = '♥';
    } catch {
      button.disabled = false;
      showToast('That vote could not be saved.');
    }
  });
});

const reviewsSection = document.querySelector('.reviews-section[data-destination-slug]');
if (reviewsSection && !reviewsSection.querySelector('.review-helpful')) {
  fetch(`/api/v2/destinations/${reviewsSection.dataset.destinationSlug}/reviews?limit=50`)
    .then((response) => response.ok ? response.json() : { items: [] })
    .then((payload) => (payload.items || []).forEach((review, index) => {
      const card = reviewsSection.querySelectorAll('.review-card')[index];
      if (!card) return;
      const button = document.createElement('button');
      button.className = 'review-helpful';
      button.type = 'button';
      button.dataset.reviewId = review.id;
      button.setAttribute('aria-label', `Mark review by ${review.full_name} as helpful`);
      button.innerHTML = `<span aria-hidden="true">♡</span> Helpful <span class="review-helpful-count">${review.helpful_count}</span>`;
      card.appendChild(button);
      const report = document.createElement('button');
      report.className = 'review-report';
      report.type = 'button';
      report.textContent = 'Report';
      card.appendChild(report);
      report.addEventListener('click', async () => {
        const reason = window.prompt('Tell us what needs attention (5–300 characters):');
        if (!reason || reason.trim().length < 5) return;
        report.disabled = true;
        try {
          const response = await fetch(`/api/v2/reviews/${review.id}/report`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason: reason.trim() }),
          });
          report.textContent = response.ok ? 'Reported' : 'Try again';
        } catch {
          report.textContent = 'Try again';
        } finally {
          report.disabled = false;
        }
      });
      button.addEventListener('click', () => {
        button.disabled = true;
        fetch(`/api/v2/reviews/${button.dataset.reviewId}/helpful`, { method: 'POST' })
          .then((response) => response.ok ? response.json() : Promise.reject(new Error('vote failed')))
          .then((data) => { button.querySelector('.review-helpful-count').textContent = data.helpful_count; button.classList.add('is-voted'); button.querySelector('span').textContent = '♥'; })
          .catch(() => { button.disabled = false; showToast('That vote could not be saved.'); });
      });
    }));
}

const favoriteButtons = [...document.querySelectorAll('.favorite-toggle')];
const favoritesKey = 'roamly-favorites';

function readFavorites() {
  try {
    return JSON.parse(readLocalStorage(favoritesKey, '[]'));
  } catch {
    return [];
  }
}

function syncFavoriteButton(button, favorites) {
  const saved = favorites.includes(button.dataset.favoriteId);
  button.setAttribute('aria-pressed', String(saved));
  button.classList.toggle('is-saved', saved);
  button.innerHTML = `<span aria-hidden="true">${saved ? '♥' : '♡'}</span> ${saved ? 'Saved' : 'Save trip'}`;
}

if (favoriteButtons.length) {
  let favorites = readFavorites();
  favoriteButtons.forEach((button) => {
    syncFavoriteButton(button, favorites);
    button.addEventListener('click', () => {
      const id = button.dataset.favoriteId;
      favorites = favorites.includes(id)
        ? favorites.filter((favorite) => favorite !== id)
        : [...favorites, id];
      writeLocalStorage(favoritesKey, JSON.stringify(favorites));
      favoriteButtons.forEach((item) => syncFavoriteButton(item, favorites));
      showToast(favorites.includes(id) ? 'Trip saved for later.' : 'Trip removed from saved trips.');
      const destinationId = button.dataset.destinationId;
      if (destinationId) {
        const method = favorites.includes(id) ? 'POST' : 'DELETE';
        fetch(`/api/v2/saved-trips/${encodeURIComponent(destinationId)}`, { method }).catch(() => {
          showToast('Saved locally; server sync is temporarily unavailable.');
        });
      }
    });
  });
}

const savedGrid = document.querySelector('#saved-grid');

function createSavedDestinationCard(destination) {
  const link = document.createElement('a');
  link.className = 'destination-card';
  link.href = `/destinations/${encodeURIComponent(destination.slug)}`;
  const imageWrap = document.createElement('div');
  imageWrap.className = 'card-image-wrap';
  const image = document.createElement('img');
  image.src = `/static/images/${encodeURIComponent(destination.image)}`;
  image.alt = destination.name;
  image.loading = 'lazy';
  image.decoding = 'async';
  const category = document.createElement('span');
  category.className = 'card-category';
  category.textContent = destination.category;
  imageWrap.append(image, category);
  const body = document.createElement('div');
  body.className = 'card-body';
  const details = document.createElement('div');
  const title = document.createElement('h3');
  title.textContent = destination.name;
  const state = document.createElement('p');
  state.textContent = `${destination.state} · ${destination.duration}`;
  details.append(title, state);
  const arrow = document.createElement('span');
  arrow.className = 'card-arrow';
  arrow.textContent = '↗';
  body.append(details, arrow);
  const description = document.createElement('p');
  description.className = 'card-description';
  description.textContent = destination.description;
  link.append(imageWrap, body, description);
  return link;
}

if (savedGrid) {
  const savedEmpty = document.querySelector('#saved-empty');
  const savedStatus = document.querySelector('#saved-status');
  const renderSavedTrips = (saved) => {
      savedGrid.querySelectorAll('.saved-skeleton').forEach((skeleton) => skeleton.remove());
      savedGrid.setAttribute('aria-busy', 'false');
      if (!saved.length) {
        savedEmpty.hidden = false;
        savedEmpty.textContent = 'No saved trips yet. Open a destination and choose “Save trip”.';
        if (savedStatus) savedStatus.textContent = 'No saved trips yet.';
        return;
      }
      savedEmpty.remove();
      savedGrid.replaceChildren(...saved.map(createSavedDestinationCard));
      if (savedStatus) savedStatus.textContent = `${saved.length} saved trip${saved.length === 1 ? '' : 's'} loaded.`;
  };
  fetch('/api/v2/saved-trips')
    .then((response) => response.ok ? response.json() : Promise.reject(new Error('saved trips unavailable')))
    .then((payload) => renderSavedTrips(payload.items || []))
    .catch(() => {
      const savedIds = readFavorites();
      fetch('/api/v1/destinations?limit=50')
        .then((response) => response.json())
        .then((destinations) => renderSavedTrips(destinations.filter((destination) => savedIds.includes(destination.slug))))
        .catch(() => {
          savedGrid.querySelectorAll('.saved-skeleton').forEach((skeleton) => skeleton.remove());
          savedGrid.setAttribute('aria-busy', 'false');
          savedEmpty.hidden = false;
          savedEmpty.textContent = 'Saved trips are temporarily unavailable.';
          if (savedStatus) savedStatus.textContent = 'Saved trips are temporarily unavailable.';
        });
    });
}
document.querySelector('#clear-saved')?.addEventListener('click', () => {
  removeLocalStorage(favoritesKey);
  window.location.reload();
});

const adminTokenInput = document.querySelector('#admin-token');
const adminFeedback = document.querySelector('#admin-feedback');
const adminStatusButtons = [...document.querySelectorAll('.admin-status-save')];
const downloadBookings = document.querySelector('#download-bookings');
const loadAnalytics = document.querySelector('#load-analytics');
const analyticsPanel = document.querySelector('#analytics-panel');

async function adminRequest(url, options = {}) {
  try {
    return await fetch(url, {
      ...options,
      headers: { ...(options.headers || {}), 'X-Admin-Token': adminTokenInput?.value || '' },
    });
  } catch {
    return new Response(null, { status: 503 });
  }
}

adminStatusButtons.forEach((button) => {
  button.addEventListener('click', async () => {
    const id = button.dataset.bookingId;
    const select = document.querySelector(`.admin-status-select[data-booking-id="${id}"]`);
    button.disabled = true;
    button.classList.add('is-loading');
    const response = await adminRequest(`/api/v2/admin/bookings/${id}/status`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: select.value }),
    });
    if (!response.ok) {
      button.disabled = false;
      button.classList.remove('is-loading');
      adminFeedback.textContent = 'Update failed. Check the admin token.';
      return;
    }
    const data = await response.json();
    const status = document.querySelector(`[data-status-for="${id}"]`);
    status.textContent = data.status;
    status.className = `status-pill status-${data.status}`;
    adminFeedback.textContent = 'Booking status updated.';
    showToast('Booking status updated.');
    button.disabled = false;
    button.classList.remove('is-loading');
  });
});

document.querySelectorAll('.admin-review-moderate').forEach((button) => {
  button.addEventListener('click', async () => {
    button.disabled = true;
    button.classList.add('is-loading');
    const response = await adminRequest(`/api/v2/admin/reviews/${button.dataset.reviewId}/moderate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approved: button.dataset.approved === '1' }),
    });
    if (!response.ok) {
      button.disabled = false;
      button.classList.remove('is-loading');
      if (adminFeedback) adminFeedback.textContent = 'Review update failed. Check the admin token.';
      return;
    }
    button.textContent = button.dataset.approved === '1' ? 'Hide' : 'Approve';
    button.dataset.approved = button.dataset.approved === '1' ? '0' : '1';
    if (adminFeedback) adminFeedback.textContent = 'Review visibility updated.';
    button.disabled = false;
    button.classList.remove('is-loading');
  });
});

document.querySelector('#mark-contact-read')?.addEventListener('click', async () => {
  const id = document.querySelector('#contact-read-id')?.value;
  const feedback = document.querySelector('#contact-feedback');
  if (!id) { feedback.textContent = 'Enter a message ID first.'; return; }
  const response = await adminRequest(`/api/v2/admin/contact-messages/${id}/read`, { method: 'POST' });
  feedback.textContent = response.ok ? 'Message marked as read.' : 'Update failed. Check the admin token.';
});

downloadBookings?.addEventListener('click', async () => {
  const response = await adminRequest('/admin/bookings.csv');
  if (!response.ok) {
    adminFeedback.textContent = 'Download failed. Check the admin token.';
    return;
  }
  const blob = await response.blob();
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = 'roamly-bookings.csv';
  link.click();
  URL.revokeObjectURL(link.href);
});

loadAnalytics?.addEventListener('click', async () => {
  loadAnalytics.disabled = true;
  loadAnalytics.textContent = 'Loading analytics…';
  try {
    const response = await adminRequest('/api/v2/admin/summary');
    if (!response.ok) { adminFeedback.textContent = 'Analytics unavailable. Check the admin token.'; return; }
    const data = await response.json();
    analyticsPanel.hidden = false;
    const statuses = Object.entries(data.bookings_by_status || {});
    const maxStatus = Math.max(1, ...statuses.map(([, count]) => count));
    const metric = (label, value) => {
      const wrapper = document.createElement('div');
      const name = document.createElement('span');
      name.textContent = label;
      const amount = document.createElement('strong');
      amount.textContent = value;
      wrapper.append(name, amount);
      return wrapper;
    };
    const chart = document.createElement('div');
    chart.className = 'analytics-status-chart';
    const chartLabel = document.createElement('span');
    chartLabel.textContent = 'Booking pipeline';
    chart.appendChild(chartLabel);
    if (!statuses.length) {
      const empty = document.createElement('small');
      empty.textContent = 'No bookings yet';
      chart.appendChild(empty);
    } else {
      statuses.forEach(([status, count]) => {
        const bar = document.createElement('div');
        bar.className = 'analytics-bar';
        const name = document.createElement('span');
        name.textContent = status;
        const fill = document.createElement('i');
        fill.style.setProperty('--bar-size', `${Math.round((count / maxStatus) * 100)}%`);
        const amount = document.createElement('strong');
        amount.textContent = count;
        bar.append(name, fill, amount);
        chart.appendChild(bar);
      });
    }
    const topDestination = data.top_destinations[0]?.name || '—';
    analyticsPanel.replaceChildren(
      metric('Messages', data.contact_messages),
      metric('Subscribers', data.newsletter_subscribers),
      metric('Reviews', data.approved_reviews),
      metric('Top destination', topDestination),
      chart,
    );
  } finally {
    loadAnalytics.disabled = false;
    loadAnalytics.textContent = 'Load analytics';
  }
});

const lightbox = document.querySelector('#lightbox');
const lightboxImage = document.querySelector('#lightbox-image');
const lightboxClose = document.querySelector('#lightbox-close');
const galleryItems = [...document.querySelectorAll('.gallery-item')];
let lightboxTrigger;

function closeLightbox() {
  if (!lightbox) return;
  lightbox.hidden = true;
  document.body.classList.remove('lightbox-open');
  if (lightboxTrigger && document.contains(lightboxTrigger)) lightboxTrigger.focus();
  lightboxTrigger = null;
}

function openLightbox(item) {
  if (!lightbox || !lightboxImage) return;
  lightboxTrigger = item;
  lightboxImage.src = item.dataset.lightboxSrc;
  lightboxImage.alt = item.dataset.lightboxAlt;
  lightbox.hidden = false;
  document.body.classList.add('lightbox-open');
  lightboxClose?.focus();
}

galleryItems.forEach((item) => {
  item.addEventListener('click', () => openLightbox(item));
  item.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      openLightbox(item);
    }
  });
});
lightboxClose?.addEventListener('click', closeLightbox);
lightbox?.addEventListener('click', (event) => { if (event.target === lightbox) closeLightbox(); });
document.addEventListener('keydown', (event) => {
  if (!lightbox || lightbox.hidden) return;
  if (event.key === 'Escape') closeLightbox();
  if (event.key === 'Tab') {
    event.preventDefault();
    lightboxClose?.focus();
  }
});
document.addEventListener('keydown', (event) => {
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
  if (event.key === '/' && searchInput) { event.preventDefault(); searchInput.focus(); }
  if (event.key === '?') showToast('Shortcut: press / to focus destination search.');
});

document.querySelector('#copy-reference')?.addEventListener('click', async (event) => {
  const reference = document.querySelector('#booking-reference')?.textContent;
  if (!reference) return;
  try {
    if (!navigator.clipboard) throw new Error('clipboard unavailable');
    await navigator.clipboard.writeText(reference);
    event.currentTarget.textContent = 'Copied ✓';
    setTimeout(() => { event.currentTarget.textContent = 'Copy reference'; }, 1800);
  } catch {
    showToast('Could not copy the booking reference.');
  }
});

const paymentPanel = document.querySelector('#payment-panel');
const paymentButton = document.querySelector('#pay-booking');
const paymentFeedback = document.querySelector('#payment-feedback');
let paymentFailureRecorded = false;

async function recordPaymentFailure(orderId, reason) {
  if (paymentFailureRecorded || !paymentPanel || !orderId) return;
  paymentFailureRecorded = true;
  try {
    await fetchWithTimeout(`/api/v2/bookings/${encodeURIComponent(paymentPanel.dataset.bookingId)}/payment/failure`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        token: paymentPanel.dataset.paymentToken,
        razorpay_order_id: orderId,
        reason,
      }),
    });
  } catch {
    /* The checkout result is still visible to the traveller if this telemetry call fails. */
  }
}

async function verifyPayment(result) {
  if (!paymentPanel) return;
  paymentFailureRecorded = true;
  if (paymentFeedback) paymentFeedback.textContent = 'Verifying your payment...';
  try {
    const response = await fetchWithTimeout(`/api/v2/bookings/${encodeURIComponent(paymentPanel.dataset.bookingId)}/payment/verify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        token: paymentPanel.dataset.paymentToken,
        razorpay_order_id: result.razorpay_order_id,
        razorpay_payment_id: result.razorpay_payment_id,
        razorpay_signature: result.razorpay_signature,
      }),
    });
    if (!response.ok) throw new Error('verification failed');
    if (paymentFeedback) paymentFeedback.textContent = 'Payment received. Your booking is still pending team confirmation.';
    if (paymentButton) {
      paymentButton.disabled = true;
      paymentButton.textContent = 'Payment received';
    }
  } catch {
    if (paymentFeedback) paymentFeedback.textContent = 'Payment was received by Razorpay but could not be verified here. Please contact Roamly with your booking reference.';
  }
}

paymentButton?.addEventListener('click', async () => {
  if (!paymentPanel) return;
  if (!window.Razorpay) {
    if (paymentFeedback) paymentFeedback.textContent = 'Razorpay checkout is temporarily unavailable. Please try again.';
    return;
  }
  paymentFailureRecorded = false;
  paymentButton.disabled = true;
  paymentButton.classList.add('is-loading');
  if (paymentFeedback) paymentFeedback.textContent = 'Preparing secure checkout...';
  try {
    const response = await fetchWithTimeout(`/api/v2/bookings/${encodeURIComponent(paymentPanel.dataset.bookingId)}/payment-order`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: paymentPanel.dataset.paymentToken }),
    });
    if (!response.ok) throw new Error('order failed');
    const order = await response.json();
    const checkout = new window.Razorpay({
      key: order.key_id,
      amount: order.amount,
      currency: order.currency,
      name: 'Roamly',
      description: `Trip request ${order.reference}`,
      order_id: order.order_id,
      prefill: { email: paymentPanel.dataset.email },
      handler: verifyPayment,
      modal: {
        ondismiss: () => {
          recordPaymentFailure(order.order_id, 'checkout_dismissed');
          if (paymentFeedback) paymentFeedback.textContent = 'Checkout was closed. You can try again.';
        },
      },
    });
    checkout.on('payment.failed', (event) => {
      recordPaymentFailure(order.order_id, event?.error?.description || 'payment_failed');
      if (paymentFeedback) paymentFeedback.textContent = 'Payment was not completed. You can try again.';
    });
    checkout.open();
  } catch {
    if (paymentFeedback) paymentFeedback.textContent = 'We could not start Razorpay checkout. Please try again.';
  } finally {
    paymentButton.disabled = false;
    paymentButton.classList.remove('is-loading');
  }
});

document.querySelector('#share-destination')?.addEventListener('click', async (event) => {
  const shareData = { title: document.title, text: 'A destination worth exploring with Roamly.', url: window.location.href };
  try {
    if (navigator.share) await navigator.share(shareData);
    else if (navigator.clipboard) {
      await navigator.clipboard.writeText(window.location.href);
      event.currentTarget.textContent = 'Link copied ✓';
      setTimeout(() => { event.currentTarget.innerHTML = 'Share <span>↗</span>'; }, 1800);
    } else {
      showToast('Sharing is not available in this browser.');
    }
  } catch {
    showToast('Sharing was cancelled or unavailable.');
  }
});

const recommendationsSection = document.querySelector('.recommendations-section[data-recommendations-slug]');
const recommendationsGrid = document.querySelector('#destination-recommendations');

function createRecommendationCard(destination) {
  const link = document.createElement('a');
  link.className = 'destination-card';
  link.href = `/destinations/${encodeURIComponent(destination.slug)}`;
  const imageWrap = document.createElement('div');
  imageWrap.className = 'card-image-wrap';
  const image = document.createElement('img');
  image.src = `/static/images/${encodeURIComponent(destination.image)}`;
  image.alt = destination.name;
  image.loading = 'lazy';
  image.decoding = 'async';
  const category = document.createElement('span');
  category.className = 'card-category';
  category.textContent = destination.category;
  imageWrap.append(image, category);
  const body = document.createElement('div');
  body.className = 'card-body';
  const details = document.createElement('div');
  const title = document.createElement('h3');
  title.textContent = destination.name;
  const meta = document.createElement('p');
  meta.textContent = `${destination.state} · ${destination.duration}`;
  const reason = document.createElement('small');
  reason.className = 'recommendation-reason';
  reason.textContent = destination.reason;
  details.append(title, meta, reason);
  const arrow = document.createElement('span');
  arrow.className = 'card-arrow';
  arrow.textContent = '↗';
  body.append(details, arrow);
  link.append(imageWrap, body);
  return link;
}

if (recommendationsSection && recommendationsGrid) {
  fetchWithTimeout(`/api/v2/destination-recommendations?slug=${encodeURIComponent(recommendationsSection.dataset.recommendationsSlug)}`)
    .then((response) => response.ok ? response.json() : Promise.reject(new Error('recommendations unavailable')))
    .then((payload) => {
      recommendationsGrid.setAttribute('aria-busy', 'false');
      const items = payload.items || [];
      recommendationsGrid.replaceChildren(...(items.length ? items.map(createRecommendationCard) : [Object.assign(document.createElement('p'), { className: 'empty-state', textContent: 'No similar places are available yet.' })]));
    })
    .catch(() => {
      recommendationsGrid.setAttribute('aria-busy', 'false');
      recommendationsGrid.replaceChildren(Object.assign(document.createElement('p'), { className: 'empty-state', textContent: 'Recommendations are temporarily unavailable.' }));
    });
}

const bookingLookupForm = document.querySelector('#booking-lookup-form');
const bookingLookupFeedback = document.querySelector('#booking-lookup-feedback');
const bookingLookupResult = document.querySelector('#booking-lookup-result');
bookingLookupForm?.addEventListener('submit', async (event) => {
  event.preventDefault();
  const reference = bookingLookupForm.elements.reference.value.trim().toUpperCase();
  const email = bookingLookupForm.elements.email.value.trim().toLowerCase();
  if (!/^TRV-\d{5,}$/.test(reference) || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
    if (bookingLookupFeedback) bookingLookupFeedback.textContent = 'Enter a valid reference and email address.';
    return;
  }
  const button = bookingLookupForm.querySelector('button[type="submit"]');
  if (button) { button.disabled = true; button.classList.add('is-loading'); }
  if (bookingLookupFeedback) bookingLookupFeedback.textContent = 'Checking your request…';
  try {
    const response = await fetchWithTimeout('/api/v2/booking-lookup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reference, email }),
    });
    if (!response.ok) throw new Error('not found');
    const booking = await response.json();
    if (bookingLookupResult) {
      bookingLookupResult.hidden = false;
      bookingLookupResult.replaceChildren();
      const heading = document.createElement('h2');
      heading.textContent = booking.destination;
      const details = document.createElement('p');
      details.textContent = `${booking.reference} · ${booking.status} · ${booking.departure_date} · ${booking.travelers} traveller${booking.travelers === 1 ? '' : 's'}`;
      const amount = document.createElement('strong');
      amount.textContent = `Estimated total: ₹${Number(booking.quoted_amount).toLocaleString('en-IN')}`;
      bookingLookupResult.append(heading, details, amount);
    }
    if (bookingLookupFeedback) bookingLookupFeedback.textContent = 'Request found.';
  } catch {
    if (bookingLookupResult) bookingLookupResult.hidden = true;
    if (bookingLookupFeedback) bookingLookupFeedback.textContent = 'No request matched that reference and email.';
  } finally {
    if (button) { button.disabled = false; button.classList.remove('is-loading'); }
  }
});

const contactForm = document.querySelector('#contact-form');
contactForm?.addEventListener('submit', async (event) => {
  if (!window.fetch) return;
  event.preventDefault();
  const fields = contactForm.elements;
  const button = contactForm.querySelector('button[type="submit"]');
  const feedback = document.querySelector('#contact-feedback');
  if (button) { button.disabled = true; button.classList.add('is-loading'); }
  if (feedback) feedback.textContent = 'Sending your note…';
  const requestKey = window.crypto?.randomUUID?.() || `contact-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  try {
    const response = await fetchWithTimeout('/api/v2/contact', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Idempotency-Key': requestKey },
      body: JSON.stringify({
        full_name: fields.full_name.value.trim(),
        email: fields.email.value.trim(),
        subject: fields.subject.value.trim(),
        message: fields.message.value.trim(),
        website: fields.website?.value || '',
        turnstile_token: fields['cf-turnstile-response']?.value || '',
      }),
    });
    if (!response.ok) throw new Error('contact failed');
    contactForm.reset();
    if (feedback) feedback.textContent = 'Thanks — your message has been received.';
    showToast('Message received.');
  } catch {
    if (feedback) feedback.textContent = 'We could not send that message. Please try again.';
  } finally {
    if (button) { button.disabled = false; button.classList.remove('is-loading'); }
  }
});

const newsletterForm = document.querySelector('#newsletter-form');
newsletterForm?.addEventListener('submit', async (event) => {
  if (!window.fetch) return;
  event.preventDefault();
  const email = newsletterForm.elements.email.value.trim();
  const feedback = document.querySelector('#newsletter-feedback');
  const button = newsletterForm.querySelector('button[type="submit"]');
  if (button) button.disabled = true;
  if (feedback) feedback.textContent = 'Joining…';
  try {
    const response = await fetchWithTimeout('/api/v2/newsletter/subscribe', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    });
    if (!response.ok) throw new Error('subscribe failed');
    const payload = await response.json();
    if (feedback) feedback.textContent = payload.status === 'already_subscribed' ? 'You are already on the list.' : 'You are on the list.';
    newsletterForm.reset();
  } catch {
    if (feedback) feedback.textContent = 'We could not save that subscription. Try again.';
  } finally {
    if (button) button.disabled = false;
  }
});
