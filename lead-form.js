(() => {
  "use strict";

  const form = document.querySelector("#lead-form");
  const maxContact = document.querySelector("[data-max-contact]");
  if (!form || !maxContact) return;

  const venue = form.querySelector("#lead-venue");
  const activity = form.querySelector("#lead-activity");
  const comment = form.querySelector("#lead-comment");
  const submit = form.querySelector("button[type=submit]");
  const status = form.querySelector("#lead-status");
  const draft = form.querySelector("#lead-draft");
  const message = form.querySelector("#lead-message");
  const openMax = form.querySelector("#lead-max");
  openMax.href = maxContact.href;

  form.addEventListener("input", () => {
    draft.hidden = true;
    message.value = "";
    status.textContent = "";
  });

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled) return;

    const note = comment.value.trim();
    const lines = [
      "Здравствуйте! Хочу обсудить монтаж видео для площадки.",
      "Площадка: " + venue.value.trim(),
      "Активность: " + activity.value
    ];
    if (note) lines.push("Комментарий: " + note);

    const text = lines.join("\n");
    message.value = text;
    draft.hidden = false;
    submit.disabled = true;

    try {
      await navigator.clipboard.writeText(text);
      if (message.value !== text) return;
      status.textContent = "Текст скопирован. Вставьте его в чате MAX и отправьте сообщение.";
      openMax.click();
    } catch {
      if (message.value !== text) return;
      status.textContent = "Скопируйте готовый текст вручную, затем откройте MAX.";
      message.focus();
      message.select();
    } finally {
      submit.disabled = false;
    }
  });

  form.hidden = false;
})();
