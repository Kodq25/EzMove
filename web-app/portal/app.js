(() => {
  const API = (window.EZMOVE_API_BASE_URL || '').replace(/\/$/, '');
  const tokenKey = 'ezmove_customer_api_key';
  const key = () => localStorage.getItem(tokenKey);
  const request = async (path, options = {}) => {
    const response = await fetch(`${API}${path}`, { ...options, headers: {
      'X-API-Key': key() || '', 'Content-Type': 'application/json', ...(options.headers || {})
    }});
    if (response.status === 401) { localStorage.removeItem(tokenKey); location.href = 'index.html'; throw new Error('Your API key was rejected. Please sign in again.'); }
    if (response.status === 429) throw new Error('Rate limit exceeded. Please try again later.');
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
    return body;
  };
  const showError = (id, error) => { const el = document.getElementById(id); if (el) { el.textContent = error.message; el.hidden = false; } };
  const dateText = value => value ? new Date(value * 1000).toLocaleString() : 'Never used';

  const login = document.getElementById('login-form');
  if (login) {
    if (key()) location.replace('dashboard.html');
    login.addEventListener('submit', async event => {
      event.preventDefault();
      const field = document.getElementById('api-key');
      localStorage.setItem(tokenKey, field.value.trim());
      try { await request('/v1/api/me'); location.href = 'dashboard.html'; }
      catch (error) { localStorage.removeItem(tokenKey); showError('login-error', error); }
    });
    return;
  }
  if (!document.getElementById('keys-list')) return;
  if (!key()) { location.replace('index.html'); return; }

  const load = async () => {
    try {
      const data = await request('/v1/api/me');
      document.getElementById('customer-name').textContent = data.customer.name;
      document.getElementById('customer-meta').textContent = data.customer.email;
      document.getElementById('tier').textContent = `${data.customer.tier} tier`;
      renderKeys(data.keys);
      await loadUsage();
    } catch (error) { showError('dashboard-error', error); }
  };
  const renderKeys = keys => {
    const list = document.getElementById('keys-list');
    list.replaceChildren();
    if (!keys.length) { list.innerHTML = '<p class="muted">No API keys yet. Generate one to get started.</p>'; return; }
    keys.forEach(item => {
      const card = document.createElement('article'); card.className = 'key-card';
      const details = document.createElement('div');
      const title = document.createElement('div'); title.className = 'key-title';
      const prefix = document.createElement('code'); prefix.textContent = `${item.prefix}…`;
      const status = document.createElement('span'); status.className = `status ${item.is_active ? 'active' : 'revoked'}`; status.textContent = item.is_active ? 'Active' : 'Revoked';
      title.append(prefix, status);
      const meta = document.createElement('p'); meta.className = 'muted key-meta'; meta.textContent = `${item.scopes.join(', ')} · ${item.rate_limit_per_min}/min · Created ${dateText(item.created_at)} · Last used ${dateText(item.last_used_at)}`;
      details.append(title, meta); card.append(details);
      if (item.is_active) { const button = document.createElement('button'); button.className = 'danger-button'; button.textContent = 'Revoke'; button.addEventListener('click', async () => {
        if (!window.confirm(`Revoke ${item.prefix}…? Apps using this key will stop working.`)) return;
        try { await request(`/v1/api/keys/${encodeURIComponent(item.id)}`, { method: 'DELETE' }); await load(); }
        catch (error) { showError('dashboard-error', error); }
      }); card.append(button); }
      list.append(card);
    });
  };
  const loadUsage = async () => {
    const days = Number(document.getElementById('period').value);
    const end = new Date(); const start = new Date(); start.setDate(end.getDate() - days + 1);
    const fmt = date => date.toISOString().slice(0, 10);
    const data = await request(`/v1/api/usage?start_date=${fmt(start)}&end_date=${fmt(end)}&group_by=day`);
    document.getElementById('total-requests').textContent = data.total_requests.toLocaleString();
    document.getElementById('rate-limit').textContent = `${data.rate_limit_per_min} / min`;
    document.getElementById('daily-quota').textContent = data.daily_quota == null ? 'Unlimited' : data.daily_quota.toLocaleString();
    const daily = document.getElementById('daily-usage'); daily.replaceChildren();
    if (!data.by_day.length) daily.innerHTML = '<p class="muted">No requests in this period.</p>';
    data.by_day.forEach(row => { const line = document.createElement('div'); line.className = 'usage-row'; line.innerHTML = `<span>${row.date}</span><strong>${row.count.toLocaleString()}</strong>`; daily.append(line); });
    const endpoints = document.getElementById('endpoint-usage'); endpoints.replaceChildren();
    const entries = Object.entries(data.by_endpoint);
    if (!entries.length) endpoints.innerHTML = '<p class="muted">No endpoint activity.</p>';
    entries.forEach(([name, count]) => { const line = document.createElement('div'); line.className = 'usage-row'; const label = document.createElement('code'); label.textContent = name; const amount = document.createElement('strong'); amount.textContent = count.toLocaleString(); line.append(label, amount); endpoints.append(line); });
  };
  document.getElementById('new-key').addEventListener('click', async () => {
    try { const data = await request('/v1/api/keys', { method: 'POST' }); document.getElementById('new-key-value').textContent = data.key; document.getElementById('new-key-dialog').showModal(); await load(); }
    catch (error) { showError('dashboard-error', error); }
  });
  document.getElementById('copy-key').addEventListener('click', async event => { await navigator.clipboard.writeText(document.getElementById('new-key-value').textContent); event.currentTarget.textContent = 'Copied'; });
  document.getElementById('close-key-dialog').addEventListener('click', () => document.getElementById('new-key-dialog').close());
  document.getElementById('period').addEventListener('change', () => loadUsage().catch(error => showError('dashboard-error', error)));
  document.getElementById('logout').addEventListener('click', () => { localStorage.removeItem(tokenKey); location.href = 'index.html'; });
  load();
})();
