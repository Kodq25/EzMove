(() => {
  const loginSection = document.getElementById('admin-login');
  const portal = document.getElementById('admin-portal');
  const post = async (body) => {
    const response = await fetch('/api/admin', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
    return data;
  };
  const setError = (id, error) => { const el = document.getElementById(id); el.textContent = error.message; el.hidden = false; };
  const dateText = value => new Date(value * 1000).toLocaleDateString();
  const showPortal = () => { loginSection.hidden = true; portal.hidden = false; document.getElementById('admin-logout').hidden = false; };
  const showLogin = () => { loginSection.hidden = false; portal.hidden = true; document.getElementById('admin-logout').hidden = true; };

  const loadCustomers = async () => {
    const error = document.getElementById('list-error'); error.hidden = true;
    try {
      const result = await post({ action: 'list' });
      showPortal();
      const body = document.getElementById('customers-body'); body.replaceChildren();
      document.getElementById('customer-count').textContent = `${result.customers.length} account${result.customers.length === 1 ? '' : 's'}`;
      if (!result.customers.length) {
        const row = document.createElement('tr'); const cell = document.createElement('td');
        cell.colSpan = 6; cell.className = 'admin-empty'; cell.textContent = 'No customer accounts yet.'; row.append(cell); body.append(row); return;
      }
      result.customers.forEach(customer => {
        const row = document.createElement('tr');
        const name = document.createElement('td'); name.textContent = customer.name;
        const email = document.createElement('td'); email.textContent = customer.contact_email;
        const tierCell = document.createElement('td'); const tier = document.createElement('select');
        ['free', 'standard', 'enterprise'].forEach(value => { const option = document.createElement('option'); option.value = value; option.textContent = value; tier.append(option); });
        if (!['free', 'standard', 'enterprise'].includes(customer.tier)) { const option = document.createElement('option'); option.value = customer.tier; option.textContent = customer.tier; tier.append(option); }
        tier.value = customer.tier; tierCell.append(tier);
        const statusCell = document.createElement('td'); const status = document.createElement('label'); status.className = 'admin-status-toggle';
        const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.checked = customer.is_active;
        const statusText = document.createElement('span'); statusText.textContent = customer.is_active ? 'Active' : 'Inactive';
        checkbox.addEventListener('change', () => { statusText.textContent = checkbox.checked ? 'Active' : 'Inactive'; });
        status.append(checkbox, statusText); statusCell.append(status);
        const created = document.createElement('td'); created.textContent = dateText(customer.created_at);
        const actionCell = document.createElement('td'); const save = document.createElement('button'); save.className = 'admin-secondary admin-save'; save.textContent = 'Save';
        save.addEventListener('click', async () => {
          save.disabled = true; save.textContent = 'Saving…';
          try { await post({ action: 'update', customer_id: customer.id, customer: { tier: tier.value, is_active: checkbox.checked } }); await loadCustomers(); }
          catch (e) { setError('list-error', e); save.disabled = false; save.textContent = 'Save'; }
        });
        actionCell.append(save); row.append(name, email, tierCell, statusCell, created, actionCell); body.append(row);
      });
    } catch (error) {
      if (/session expired/i.test(error.message)) showLogin();
      else if (!loginSection.hidden) setError('admin-login-error', error);
      else setError('list-error', error);
    }
  };

  document.getElementById('admin-pin-form').addEventListener('submit', async event => {
    event.preventDefault();
    const message = document.getElementById('admin-login-error'); message.hidden = true;
    const input = document.getElementById('admin-pin'); const button = event.currentTarget.querySelector('button');
    button.disabled = true;
    try { await post({ action: 'login', pin: input.value }); input.value = ''; await loadCustomers(); }
    catch (error) { setError('admin-login-error', error); }
    finally { button.disabled = false; }
  });
  document.getElementById('create-customer-form').addEventListener('submit', async event => {
    event.preventDefault(); const form = event.currentTarget; const button = form.querySelector('button');
    document.getElementById('create-error').hidden = true; button.disabled = true;
    try {
      const values = new FormData(form);
      const result = await post({ action: 'create', customer: { name: values.get('name'), contact_email: values.get('contact_email'), tier: values.get('tier') } });
      document.getElementById('initial-key-value').textContent = result.initial_key;
      document.getElementById('initial-key-dialog').showModal(); form.reset(); await loadCustomers();
    } catch (error) { setError('create-error', error); }
    finally { button.disabled = false; }
  });
  document.getElementById('refresh-customers').addEventListener('click', loadCustomers);
  document.getElementById('admin-logout').addEventListener('click', async () => {
    try { await post({ action: 'logout' }); } finally { showLogin(); }
  });
  document.getElementById('copy-initial-key').addEventListener('click', async event => {
    await navigator.clipboard.writeText(document.getElementById('initial-key-value').textContent);
    event.currentTarget.textContent = 'Copied';
  });
  document.getElementById('close-initial-key').addEventListener('click', () => {
    document.getElementById('initial-key-dialog').close(); document.getElementById('initial-key-value').textContent = '';
  });
  loadCustomers();
})();
