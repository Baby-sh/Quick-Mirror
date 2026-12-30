const feed = document.querySelector('#feed');
const guide = document.querySelector('#guide');
const copy = document.querySelector('#copy');
const feedback = document.querySelector('#feedback');
const url = feed.textContent.trim();
document.querySelector('#add').href = `vcc://vpm/addRepo?url=${encodeURIComponent(url)}`;
copy.hidden = false;
let reset;
copy.addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(url);
    copy.textContent = 'URL copied';
    feedback.textContent = 'Repository URL copied.';
    clearTimeout(reset);
    reset = setTimeout(() => {
      copy.textContent = 'Copy repository URL';
      feedback.textContent = '';
    }, 2500);
  } catch {
    guide.open = true;
    feed.focus();
    window.getSelection().selectAllChildren(feed);
    feedback.textContent = 'URL selected. Use your device’s copy command.';
  }
});

const rows = Array.from(document.querySelectorAll('article'));
const search = document.querySelector('#search');
const more = document.querySelector('#more');
const pageSize = 8;
let limit = pageSize;

function filterPackages() {
  const query = search.value.trim().toLowerCase();
  let matches = 0;
  for (const row of rows) {
    const match = row.textContent.toLowerCase().includes(query);
    if (match) matches++;
    row.hidden = !match || matches > limit;
  }
  document.querySelector('#empty').hidden = matches !== 0;
  more.hidden = matches <= limit;
}

if (rows.length > 1) {
  search.hidden = false;
  search.value = new URL(location.href).searchParams.get('q') || '';
  search.addEventListener('input', () => {
    const locationUrl = new URL(location.href);
    if (search.value) locationUrl.searchParams.set('q', search.value);
    else locationUrl.searchParams.delete('q');
    if (location.protocol !== 'file:') history.replaceState(null, '', locationUrl);
    limit = pageSize;
    filterPackages();
  });
  more.addEventListener('click', () => {
    limit += pageSize;
    filterPackages();
  });
  filterPackages();
}
