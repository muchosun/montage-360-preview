(() => {
  "use strict";
  const config = window.M360_LEAD_CONFIG;
  const section = document.querySelector("#lead");
  const form = document.querySelector("#lead-form");
  if (typeof window.crypto?.randomUUID !== "function") return;
  if (!config || !config.enabled || !section || !form || location.protocol !== "https:" || location.hostname !== "montazh360.ru") return;
  let endpoint, privacy;
  try {
    endpoint = new URL(config.endpoint);
    privacy = new URL(config.privacyUrl);
    if (endpoint.protocol !== "https:" || !/^[a-z0-9]+(?:\.[a-z0-9]+)?\.apigw\.yandexcloud\.net$/.test(endpoint.hostname) || endpoint.port || endpoint.pathname !== "/leads" || endpoint.search || endpoint.hash || endpoint.username || endpoint.password ||
        privacy.origin !== "https://montazh360.ru" || privacy.pathname === "/" || privacy.search || privacy.hash || privacy.username || privacy.password || !config.consentVersion) return;
  } catch { return; }
  const button = form.querySelector('[type="submit"]');
  const status = document.querySelector("#lead-status");
  const errorBox = document.querySelector("#lead-error");
  const consentLink = form.querySelector("[data-privacy-link]");
  const contact = form.elements.namedItem("contact");
  const type = form.elements.namedItem("contact_type");
  const attemptKey = "m360_max_lead_attempt_v1";
  const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
  const uncertain = "Не получили подтверждение от MAX. Сообщение могло дойти. Не отправляйте заявку повторно — свяжитесь напрямую и назовите номер ";
  let attempt;
  try {
    const saved = JSON.parse(sessionStorage.getItem(attemptKey) || "null");
    if (uuid.test(saved?.id || "")) attempt = saved;
  } catch { /* The current page still prevents accidental repeats. */ }

  function remember(value) {
    attempt = value;
    try {
      if (value) sessionStorage.setItem(attemptKey, JSON.stringify(value));
      else sessionStorage.removeItem(attemptKey);
    } catch { /* Optional storage. */ }
  }

  function clearErrors() {
    errorBox.hidden = true;
    for (const error of form.querySelectorAll(".field-error")) { error.textContent = ""; error.hidden = true; }
    for (const field of form.elements) field.removeAttribute("aria-invalid");
  }
  function showErrors(errors) {
    let first;
    for (const [key, message] of Object.entries(errors)) {
      const field = form.elements.namedItem(key);
      const error = document.getElementById("lead-error-" + key);
      if (field && error) {
        field.setAttribute("aria-invalid", "true");
        error.textContent = message;
        error.hidden = false;
        first = first || field;
      }
    }
    if (first) first.focus();
  }
  function clearField(field) {
    if (!field || !field.name) return;
    field.removeAttribute("aria-invalid");
    const error = document.getElementById("lead-error-" + field.name);
    if (error) { error.hidden = true; error.textContent = ""; }
    errorBox.hidden = true;
  }
  function busy(value) {
    form.setAttribute("aria-busy", String(value));
    for (const field of form.elements) field.disabled = value;
  }
  form.addEventListener("input", event => clearField(event.target));
  form.addEventListener("change", event => clearField(event.target));
  function contactMode() {
    clearField(contact);
    contact.type = type.value === "email" ? "email" : type.value === "phone" ? "tel" : "text";
    contact.inputMode = type.value === "phone" ? "tel" : type.value === "email" ? "email" : "text";
    contact.autocomplete = type.value === "phone" ? "tel" : type.value === "email" ? "email" : "username";
    document.querySelector("#contact-hint").textContent = type.value === "phone" ? "Например, +7 900 000-00-00" : type.value === "email" ? "Адрес, на который можно ответить" : "Имя пользователя, например @username";
  }
  type.addEventListener("change", contactMode);
  contactMode();
  consentLink.href = privacy.href;
  if (attempt) {
    busy(true);
    form.setAttribute("aria-busy", "false");
    button.textContent = attempt.confirmed ? "Заявка принята" : "Проверьте доставку";
    status.textContent = attempt.confirmed ? "Заявка принята. Номер " + attempt.id : uncertain + attempt.id;
  }
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (attempt) return;
    clearErrors();
    const errors = {};
    if (!form.elements.namedItem("venue").value.trim()) errors.venue = "Укажите название или ссылку на площадку.";
    for (const field of form.elements) {
      if (field.willValidate && !field.validity.valid) errors[field.name] = field.validity.valueMissing ? "Заполните поле." : "Проверьте значение.";
    }
    if (!form.elements.namedItem("consent").checked) errors.consent = "Для ответа на заявку нужно ваше согласие.";
    if (type.value === "phone" && !/^\d{10,15}$/.test(contact.value.replace(/[\s()+-]/g, ""))) errors.contact = "Укажите телефон с кодом страны.";
    if (type.value === "telegram" && !/^[A-Za-z0-9_]{5,32}$/.test(contact.value.replace(/^https:\/\/t\.me\//, "").replace(/^@/, ""))) errors.contact = "Проверьте имя пользователя Telegram.";
    if (Object.keys(errors).length) { showErrors(errors); return; }
    const value = name => form.elements.namedItem(name).value.trim();
    const id = crypto.randomUUID();
    const data = {
      request_id: id,
      venue: value("venue"),
      activity: value("activity"),
      contact_type: type.value,
      contact: contact.value.trim(),
      comment: value("comment"),
      consent: true,
      consent_version: config.consentVersion
    };
    remember({id, confirmed:false});
    busy(true);
    button.textContent = "Отправляем…";
    status.textContent = "Ждём подтверждение от MAX.";
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(endpoint.href, {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data),
        signal:controller.signal, credentials:"omit", redirect:"error", referrerPolicy:"no-referrer"
      });
      const result = await response.json();
      if (response.status === 200 && result?.confirmed === true && result.id === id) {
        remember({id, confirmed:true});
        form.reset();
        status.textContent = "Заявка принята. Номер " + id + ". Свяжемся с вами по указанному контакту.";
        button.textContent = "Заявка принята";
        const counter = Number(window.M360_ANALYTICS?.counterId);
        if (window.M360_ANALYTICS_READY && counter > 0 && typeof window.ym === "function") {
          try { window.ym(counter, "reachGoal", "lead_form_success"); } catch { /* Delivery remains confirmed. */ }
        }
        return;
      }
      const validation = response.status === 422 && result?.error === "validation";
      const rejected = response.status === 502 && result?.error === "messenger_rejected";
      const disabled = response.status === 503 && result?.error === "disabled";
      if (validation || rejected || disabled) {
        remember(null);
        busy(false);
        if (validation && result.errors) showErrors(result.errors);
        errorBox.textContent = validation ? "Проверьте поля и отправьте заявку ещё раз." :
          "Заявка не отправлена. Можно попробовать ещё раз или связаться напрямую.";
        errorBox.hidden = false;
        status.textContent = "";
        button.textContent = "Отправить заявку";
        return;
      }
      status.textContent = uncertain + id;
      button.textContent = "Проверьте доставку";
    } catch {
      status.textContent = uncertain + id;
      button.textContent = "Проверьте доставку";
    } finally {
      clearTimeout(timeout);
      form.setAttribute("aria-busy", "false");
    }
  });
  section.hidden = false;
  document.querySelectorAll("[data-lead-cta]").forEach(link => {
    link.href = "#lead";
    link.textContent = "Оставить заявку";
  });
  document.querySelectorAll("[data-lead-reveal]").forEach(link => { link.hidden = false; });
  if (location.hash === "#lead") section.scrollIntoView();
})();
