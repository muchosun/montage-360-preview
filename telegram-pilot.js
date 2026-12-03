(() => {
  'use strict';

  const origin = 'https://montazh360.ru';
  const section = document.querySelector('#telegram-pilot');
  if (location.origin !== origin || !section?.dataset.endpoint || !window.crypto?.randomUUID) return;

  let endpoint;
  try {
    endpoint = new URL(section.dataset.endpoint);
    if (endpoint.protocol !== 'https:' || !/^[a-z0-9]+\.apigw\.yandexcloud\.net$/.test(endpoint.hostname) ||
        endpoint.pathname !== '/telegram-pilot' || endpoint.port || endpoint.search ||
        endpoint.hash || endpoint.username || endpoint.password) return;
  } catch { return; }

  const form = section.querySelector('form');
  const access = form.querySelector('input');
  const button = form.querySelector('button');
  const status = section.querySelector('[role="status"]');
  const attemptKey = 'm360_telegram_pilot_attempt';
  const unconfirmed = 'Telegram мог принять сообщение. Проверьте чат перед новой попыткой. При необходимости свяжитесь с нами напрямую.';

  try {
    const attempt = sessionStorage.getItem(attemptKey);
    if (attempt) {
      button.disabled = access.disabled = true;
      status.textContent = attempt === 'confirmed'
        ? 'Telegram подтвердил тестовое сообщение в этой вкладке.'
        : unconfirmed + ' Код ' + attempt;
    }
  } catch { /* A locked attempt still stays locked while this page is open. */ }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (button.disabled) return;
    const accessKey = access.value.trim();
    if (!/^[A-Za-z0-9_-]{32,96}$/.test(accessKey)) {
      status.textContent = 'Введите выданный ключ доступа.';
      access.focus();
      return;
    }
    const reference = crypto.randomUUID();
    button.disabled = access.disabled = true;
    access.value = '';
    status.textContent = 'Ждём подтверждение Telegram…';
    try { sessionStorage.setItem(attemptKey, reference); } catch {}
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(endpoint.href, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + accessKey },
        body: JSON.stringify({ test_id: reference }),
        credentials: 'omit',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
        signal: controller.signal,
      });
      const result = await response.json();
      if (response.status === 200 && result?.confirmed === true && result.reference === reference) {
        try { sessionStorage.setItem(attemptKey, 'confirmed'); } catch {}
        status.textContent = 'Telegram подтвердил тестовое сообщение. Код ' + reference;
        // The browser test injects this probe. A deployed synthetic pilot has no conversion.
        if (typeof window.M360TelegramPilotGoalProbe === 'function') {
          try { window.M360TelegramPilotGoalProbe(114749900, 'reachGoal', 'lead_form_success'); } catch {}
        }
        return;
      }
      if ((response.status === 401 && result?.code === 'access') ||
          (response.status === 502 && result?.code === 'telegram_rejected') ||
          (response.status === 503 && result?.code === 'disabled')) {
        try { sessionStorage.removeItem(attemptKey); } catch {}
        button.disabled = access.disabled = false;
        status.textContent = result.code === 'access' ? 'Ключ доступа не подошёл.'
          : 'Тестовое сообщение не отправлено. Можно связаться напрямую.';
        return;
      }
      status.textContent = unconfirmed + ' Код ' + reference;
    } catch {
      status.textContent = unconfirmed + ' Код ' + reference;
    } finally {
      clearTimeout(timeout);
    }
  });

  section.hidden = false;
})();
