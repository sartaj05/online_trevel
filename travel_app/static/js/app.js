const navToggle = document.querySelector('.nav-toggle');
const siteNav = document.querySelector('#site-nav');

if (navToggle && siteNav) {
  navToggle.addEventListener('click', () => {
    const isOpen = navToggle.getAttribute('aria-expanded') === 'true';
    navToggle.setAttribute('aria-expanded', String(!isOpen));
    siteNav.classList.toggle('is-open', !isOpen);
  });
}

const searchInput = document.querySelector('#destination-search');
const categorySelect = document.querySelector('#destination-category');
const cards = [...document.querySelectorAll('.searchable-card')];
const resultsCount = document.querySelector('#results-count');
const emptyState = document.querySelector('#empty-state');

function filterDestinations() {
  if (!cards.length) return;
  const search = (searchInput?.value || '').trim().toLowerCase();
  const category = categorySelect?.value || 'all';
  let visible = 0;

  cards.forEach((card) => {
    const matchesSearch = card.dataset.search.includes(search);
    const matchesCategory = category === 'all' || card.dataset.category === category;
    const shouldShow = matchesSearch && matchesCategory;
    card.hidden = !shouldShow;
    if (shouldShow) visible += 1;
  });

  if (resultsCount) resultsCount.textContent = `${visible} destination${visible === 1 ? '' : 's'}`;
  if (emptyState) emptyState.hidden = visible !== 0;
}

searchInput?.addEventListener('input', filterDestinations);
categorySelect?.addEventListener('change', filterDestinations);

const bookingDestination = document.querySelector('#booking-destination');
const bookingTravelers = document.querySelector('#booking-travelers');
const bookingEstimate = document.querySelector('#booking-estimate');

function updateBookingEstimate() {
  if (!bookingDestination || !bookingTravelers || !bookingEstimate) return;
  const selected = bookingDestination.options[bookingDestination.selectedIndex];
  const price = Number(selected?.dataset.price || 0);
  const travelers = Number(bookingTravelers.value || 0);
  bookingEstimate.textContent = price && travelers
    ? `Estimated starting total: ₹${(price * travelers).toLocaleString('en-IN')} for ${travelers} traveller${travelers === 1 ? '' : 's'}.`
    : 'Select a destination to see an estimated starting total.';
}

bookingDestination?.addEventListener('change', updateBookingEstimate);
bookingTravelers?.addEventListener('input', updateBookingEstimate);
updateBookingEstimate();
