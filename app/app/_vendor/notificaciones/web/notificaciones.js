/* Menú de notificaciones y campana. Sin dependencias.
   Notificaciones.menu(elemento, {api, titulo, ejemplos, tema})
   Notificaciones.campana(elemento, {api, tema, alinear, intervalo})
   O sin escribir JavaScript: <div data-notificaciones="menu" data-api="/notificaciones"></div> */
(() => {
  "use strict";

  const LEVELS = [["urgent", "Urgente"], ["normal", "Normal"], ["info", "Informativo"]];
  const RHYTHMS = [["now", "Al momento"], ["daily", "Cada día"], ["weekly", "Cada semana"], ["off", "No enviar"]];
  const SINGLE = [["now", "Al momento"], ["daily", "Resumen diario"], ["weekly", "Resumen semanal"]];
  const EXAMPLES = { urgent: "no puede esperar", normal: "lo habitual", info: "por si te interesa" };
  const CHANGED = "notificaciones:cambio"; // El menú avisa así a las campanas de la página.
  const LINK_POLL_MS = 2000;
  const TOAST_MS = 4500;
  const LOGIN_AGAIN = "Vuelve a entrar en la aplicación.";
  const ICONS = {
    app: "M6 9.5a6 6 0 0 1 12 0c0 5 2 6.500 2 6.500H4s2-1.500 2-6.500M10 19.500a2.200 2.200 0 0 0 4 0",
    email: "M5 5.500h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2zM4 7.500l8 6 8-6",
    telegram: "M21 4 3 11l6 2.300L18 7l-7 7.500V20l3-3.700 4 2.700z",
    ntfy: "M9.200 2.500h5.600A2.200 2.200 0 0 1 17 4.700v14.600a2.200 2.200 0 0 1-2.200 2.200H9.200A2.200 2.200 0 0 1 7 19.300V4.700a2.200 2.200 0 0 1 2.200-2.200zM11 18.500h2",
    webhook: "M9 15 15 9M10.500 6.500l1.500-1.500a4.200 4.200 0 0 1 6 6L16.500 12.500M13.500 17.500 12 19a4.200 4.200 0 0 1-6-6l1.500-1.500",
    moon: "M19.500 14.500A8 8 0 0 1 9.500 4.500a8 8 0 1 0 10 10z",
    other: "M4 12h13M12 6.500l5.500 5.500-5.500 5.500" };
  let lastId = 0;
  const uid = () => `notif-${++lastId}`;

  // --- utilidades -----------------------------------------------------------

  /** Crea un elemento. Los hijos de texto entran como texto, nunca como HTML. */
  function h(tag, props, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props || {})) {
      if (value === undefined || value === null || value === false) continue;
      if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : value);
    }
    node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== ""));
    return node;
  }

  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", ICONS[name] || ICONS.other);
    svg.append(path);
    return svg;
  }

  const button = (text, onclick, plain) =>
    h("button", { type: "button", class: `av__btn${plain ? " av__btn--plain" : ""}`, onclick }, h("span", {}, text));

  const isWeb = (url) => /^https?:\/\//i.test(url || "");
  const link = (url, text) => h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text);

  const linkButton = (url, text) =>
    h("a", { href: url, target: "_blank", rel: "noopener noreferrer", class: "av__btn av__btn--link" }, h("span", {}, text));

  /** Copia el texto de `node`; si el navegador no deja, lo deja seleccionado y devuelve false. */
  async function copyText(node) {
    try {
      await navigator.clipboard.writeText(node.textContent);
      return true;
    } catch { // Sin HTTPS no existe `clipboard`: queda la vía antigua, sobre la selección.
      getSelection().selectAllChildren(node);
      return document.execCommand("copy");
    }
  }

  function setText(node, text) {
    if (node.textContent !== text) node.textContent = text;
  }

  function applyTheme(node, theme) {
    for (const [key, value] of Object.entries(theme || {})) node.style.setProperty(`--av-${key}`, value);
  }

  class ApiError extends Error {
    constructor(message, field, status) {
      super(message);
      this.field = field;
      this.status = status;
    }
  }

  function client(api) {
    const base = (api || "/notificaciones").replace(/\/$/, "");
    return async (path, body) => {
      let response;
      let data = null;
      try {
        response = await fetch(base + path, {
          method: body === undefined ? "GET" : "POST",
          credentials: "same-origin",
          redirect: "manual",
          headers: body === undefined ? {} : { "Content-Type": "application/json" },
          body: body === undefined ? undefined : JSON.stringify(body),
        });
        if (response.type !== "opaqueredirect") data = await response.json().catch(() => null);
      } catch {
        throw new ApiError("No hay conexión con la aplicación.", null, 0);
      }
      if (response.type === "opaqueredirect" || response.status === 401 || response.status === 403)
        throw new ApiError(LOGIN_AGAIN, null, 401);
      if (!response.ok || data === null || typeof data !== "object")
        throw new ApiError((data && typeof data.error === "string" && data.error) || "Algo ha fallado. Inténtalo otra vez.",
          data && data.field, response.status);
      return data;
    };
  }

  /** Interruptor con su cabecera y su zona desplegable: vale para las vías y para «No molestar». */
  function createRow({ iconName, name, onToggle, onOpen }) {
    const panelId = uid();
    const status = h("span", { class: "av__status", role: "status" });
    const open = h("button", { type: "button", class: "av__open", "aria-expanded": "false", "aria-controls": panelId, onclick: onOpen },
      icon(iconName), h("span", {}, h("span", { class: "av__name" }, name), status));
    const toggle = h("input", { type: "checkbox", role: "switch", class: "av__switch", "aria-label": name,
      onchange: () => onToggle(toggle.checked) });
    const panel = h("div", { class: "av__panel" });
    const fold = h("div", { class: "av__fold", id: panelId }, h("div", {}, panel));
    const row = h("div", { class: "av__row" }, open, toggle);
    return {
      open, toggle, panel, row, fold,
      update({ on, expanded, text, tone }) {
        toggle.checked = on;
        open.disabled = !on;
        open.setAttribute("aria-expanded", String(on && expanded));
        setFold(fold, on && expanded);
        setText(status, text);
        status.dataset.s = tone || "";
      },
    };
  }

  function setFold(node, open) {
    node.classList.toggle("is-open", open);
    node.inert = !open;
  }

  // --- menú -----------------------------------------------------------------

  function menu(root, options = {}) {
    const request = client(options.api);
    const examples = { ...EXAMPLES, ...options.ejemplos };
    const title = options.titulo || "Notificaciones";
    const rows = new Map();   // id de vía → { row, form, expanded }
    let state = null;
    let sent = 0;             // número de la última petición lanzada
    let applied = 0;          // número de la última respuesta dibujada
    let destroyed = false;
    let quietOpen = false;
    let linkTimer = 0;

    root.classList.add("av");
    applyTheme(root, options.tema);
    const alertBox = h("p", { class: "av__error", role: "alert" });
    const retry = button("Reintentar", () => refresh(), true);
    const list = h("ul", { class: "av__list" });
    const rhythmBox = h("div");
    const digest = createDigest();
    const quiet = createQuiet();
    const whenFold = h("div", { class: "av__fold" }, h("div", {}, h("div", { class: "av__when" },
      h("h3", {}, "Cuándo te llegan"), rhythmBox, digest.node,
      h("div", { class: "av__item av__quiet" }, quiet.row, quiet.fold))));
    retry.hidden = true;
    root.replaceChildren(h("h2", {}, title),
      h("p", { class: "av__intro" }, "Enciende las vías por las que quieres enterarte."), alertBox, retry, list, whenFold);
    setFold(whenFold, false);

    /** Lanza una petición y dibuja el estado que devuelva, salvo que ya haya otro más nuevo. */
    async function load(path, body) {
      const number = ++sent;
      let data = await request(path, body);
      if (!data.channels) data = await request("/state");
      if (!destroyed && number > applied) {
        applied = number;
        state = data;
        paint();
        if (body !== undefined) document.dispatchEvent(new CustomEvent(CHANGED));
      }
    }

    function showError(error) {
      if (destroyed) return;
      setText(alertBox, error.message);
      retry.hidden = error.status !== 0;
    }

    function clearError() {
      setText(alertBox, "");
      retry.hidden = true;
    }

    async function refresh() {
      clearError();
      try { await load("/state"); } catch (error) { showError(error); }
    }

    /** Guarda un ajuste suelto; si falla, el control vuelve a lo que diga el último estado. */
    async function save(path, body) {
      clearError();
      try {
        await load(path, body);
        return true;
      } catch (error) {
        if (state) { paint.rhythmKey = ""; paint(); }
        showError(error);
        return false;
      }
    }
    const savePreferences = (body) => save("/preferences", body);

    function paint() {
      const bell = state.bell;
      paintRow({ id: "app", name: "En esta aplicación", description: "Una campana con los avisos. No hay que configurar nada",
        on: bell.on, verified: true, failing: false, status: "Funciona. Guarda los últimos 30 días", bell });
      state.channels.forEach(paintRow);
      const active = state.channels.filter((channel) => channel.on && channel.verified);
      setFold(whenFold, active.length > 0);
      if (active.length) {
        paintRhythm(active);
        digest.update(active);
        quiet.update();
      }
      watchLink();
    }

    function paintRow(channel) {
      let entry = rows.get(channel.id);
      if (!entry) {
        entry = { expanded: false };
        entry.row = createRow({
          iconName: channel.id,
          name: channel.name,
          onOpen: () => { entry.expanded = !entry.expanded; paint(); },
          onToggle: (on) => {
            entry.expanded = on && (channel.id === "app" || !entry.channel.verified);
            save(`/channels/${channel.id}`, { on });
          },
        });
        entry.form = FORMS[channel.id] ? FORMS[channel.id]() : createForm();
        entry.row.panel.append(entry.form.node);
        list.append(h("li", { class: "av__item" }, entry.row.row, entry.row.fold));
        rows.set(channel.id, entry);
      }
      entry.channel = channel;
      entry.row.update({
        on: channel.on,
        expanded: entry.expanded,
        text: channel.on ? channel.status : channel.description,
        tone: !channel.on ? "" : channel.failing ? "bad" : channel.verified ? "ok" : "",
      });
      entry.form.update(channel, entry);
    }

    // Formularios -------------------------------------------------------------

    /** Campos descritos por el backend. Un campo que el usuario haya tocado no se pisa al redibujar. */
    function createFields() {
      const main = h("div", { class: "av__pair" });
      const extra = h("div", { class: "av__pair" });
      const details = h("details", {}, h("summary", {}, "Avanzado"), extra);
      const inputs = new Map();
      function update(channel) {
        for (const field of channel.fields) {
          let item = inputs.get(field.name);
          if (!item) {
            const input = h("input", { type: field.secret ? "password" : "text", name: field.name, spellcheck: "false",
              autocomplete: field.secret ? "new-password" : "off", autocapitalize: "off" });
            input.addEventListener("input", () => { item.dirty = true; input.removeAttribute("aria-invalid"); });
            item = { input, dirty: false };
            const hint = field.hint || field.hint_url
              ? h("small", {}, field.hint, field.hint ? " " : "", isWeb(field.hint_url) ? link(field.hint_url, field.hint_url_text || "Más información") : "")
              : null;
            (field.advanced ? extra : main).append(h("label", { class: "av__field" }, h("span", {}, field.label), input, hint));
            inputs.set(field.name, item);
          }
          item.required = field.required;
          item.saved = field.saved;
          item.input.placeholder = field.secret && field.saved ? "Guardada. Escribe para cambiarla" : field.placeholder;
          if (!item.dirty && document.activeElement !== item.input) item.input.value = field.value || "";
        }
        main.classList.toggle("av__pair--one", main.children.length < 2);
        extra.classList.toggle("av__pair--one", extra.children.length < 2);
        main.hidden = !main.children.length;
        details.hidden = !extra.children.length;
      }
      return {
        main, details, update,
        values: () => Object.fromEntries([...inputs].map(([name, item]) => [name, item.input.value])),
        settle() {
          for (const item of inputs.values()) {
            item.dirty = false;
            item.input.removeAttribute("aria-invalid");
            if (item.input.type === "password") item.input.value = "";
          }
        },
        missing: () => [...inputs.values()].filter((item) => item.required && !item.saved && !item.input.value.trim()),
        mark(name) {
          const item = inputs.get(name);
          if (!item) return;
          if (details.contains(item.input)) details.open = true;
          item.input.setAttribute("aria-invalid", "true");
          item.input.focus();
        },
      };
    }

    /** Botón que comprueba los campos, llama al backend y enseña el resultado en su panel. */
    function createSubmit(fields, { path, body, busy, onDone }) {
      const error = h("p", { class: "av__error", role: "alert" });
      const submit = button("", async () => {
        const missing = fields.missing();
        setText(error, missing.map((item) => item.required).join(" "));
        if (missing.length) {
          missing.forEach((item) => item.input.setAttribute("aria-invalid", "true"));
          missing[0].input.focus();
          return;
        }
        const label = submit.textContent;
        submit.disabled = true;
        setText(submit.firstChild, busy);
        try {
          await load(path(), body());
          fields.settle();
          onDone();
        } catch (failure) {
          setText(submit.firstChild, label);
          setText(error, failure.message);
          if (failure.field) fields.mark(failure.field);
        } finally {
          submit.disabled = false;
        }
      });
      return { error, submit, label: (text) => { if (!submit.disabled) setText(submit.firstChild, text); } };
    }

    function finish(entry) {
      entry.expanded = false;
      paint();
      entry.row.open.focus({ preventScroll: true });
    }

    function createForm(before, texts = ["Guardar y probar", "Enviar otra prueba"]) {
      const fields = createFields();
      let entry = null;
      const action = createSubmit(fields, {
        path: () => `/channels/${entry.channel.id}/test`, body: () => ({ values: fields.values() }),
        busy: "Probando…", onDone: () => finish(entry) });
      let error = "";
      return {
        node: h("div", { class: "av__form" }, before ? before.node : null, fields.main, fields.details, action.error, action.submit),
        update(channel, owner) {
          entry = owner;
          if (before) before.update(channel);
          fields.update(channel);
          action.label(texts[channel.verified ? 1 : 0]);
          const next = channel.on && channel.error ? channel.error : "";
          if (next !== error) { error = next; setText(action.error, next); }
        },
      };
    }

    const FORMS = {
      app() {
        const popup = h("input", { type: "checkbox", onchange: () => save("/channels/app", { popup: popup.checked }) });
        const test = button("Enviar una prueba", () => save("/inbox/test", {}), true);
        return {
          node: h("div", { class: "av__form" }, h("label", { class: "av__check" }, popup, "Mostrar un mensaje en pantalla cuando llegue un aviso"), test),
          update(channel) { popup.checked = channel.bell.popup; },
        };
      },

      // La aplicación de iPhone no admite enlaces: ningún QR puede abrirla y hay que escribir el nombre.
      ntfy() {
        const image = h("img", { alt: "Código para suscribirse con la aplicación ntfy" });
        const topic = h("code");
        const server = h("code");
        const copy = button("Copiar nombre", async () => setText(copy.firstChild, await copyText(topic) ? "Copiado" : "Seleccionado: cópialo"), true);
        const serverStep = h("li", {}, "Activa «Use another server» y escribe ", server, ".");
        const iphone = h("ol", { class: "av__steps" },
          h("li", {}, "Instala ", link("https://apps.apple.com/app/ntfy/id1625396347", "ntfy"), " y permite las notificaciones."),
          h("li", {}, "Ábrela, pulsa + y escribe el nombre de abajo en «Topic name»."), serverStep,
          h("li", {}, "Pulsa «Subscribe» y envía aquí una prueba."));
        const scan = h("li", {}, "Escanea el código con la cámara.");
        const android = h("ol", { class: "av__steps" },
          h("li", {}, "Instala ", link("https://play.google.com/store/apps/details?id=io.heckel.ntfy", "ntfy"), " y permite las notificaciones."),
          scan, h("li", {}, "Envía aquí una prueba."));
        const subscription = h("div", { class: "av__qr" }, image, h("div", {}, topic,
          h("p", { class: "av__hint" }, "Quien conozca este nombre puede leer tus avisos. No lo compartas."), copy));
        const help = h("div", { class: "av__form", hidden: true }, iphone, android, subscription);
        let phone = "";
        let current = null;
        const show = () => {
          help.hidden = !phone;
          iphone.hidden = phone !== "iphone";
          android.hidden = phone !== "android";
          image.hidden = phone !== "android" || !current?.qr;
          setText(scan, current?.qr ? "Escanea el código con la cámara." : "Ábrela, pulsa + y escribe el nombre de abajo.");
        };
        const name = uid();
        const detected = /iPhone|iPad/.test(navigator.userAgent) ? "iphone" : /Android/.test(navigator.userAgent) ? "android" : "";
        const choice = h("div", { class: "av__seg", role: "radiogroup", "aria-label": "Tu teléfono" },
          [["iphone", "iPhone"], ["android", "Android"]].map(([value, text]) => h("label", {},
            h("input", { type: "radio", name, checked: value === detected, onchange: () => { phone = value; show(); } }), h("span", {}, text))));
        phone = detected;
        const node = h("div", { class: "av__form" }, h("p", {}, "¿Qué teléfono tienes?"), choice, help);
        return createForm({ node, update(channel) {
          current = channel;
          node.hidden = !channel.topic;
          setText(topic, channel.topic || "");
          const address = channel.fields.find((field) => field.name === "server")?.value || "";
          serverStep.hidden = !address;
          setText(server, address);
          if (channel.qr) image.src = `data:image/svg+xml,${encodeURIComponent(channel.qr)}`;
          show();
        } }, ["Enviar una prueba", "Enviar otra prueba"]);
      },

      telegram() {
        const fields = createFields();
        const action = createSubmit(fields, {
          path: () => "/channels/telegram/connect", body: () => ({ token: fields.values().token }),
          busy: "Conectando…", onDone: () => {} });
        const resend = button("Enviar otra prueba", async () => {
          resend.disabled = true;
          try { await load("/channels/telegram/test", { values: {} }); setText(action.error, ""); }
          catch (failure) { setText(action.error, failure.message); }
          finally { resend.disabled = false; }
        }, true);
        const bot = h("div");
        const name = h("b");
        const code = h("code");
        const token = h("div", { class: "av__form" },
          h("p", { class: "av__hint" }, "En Telegram, habla con ", link("https://t.me/BotFather", "@BotFather"),
            ", escribe /newbot y copia aquí la clave que te da."), fields.main, fields.details);
        const waiting = h("div", { class: "av__form" }, h("p", {}, "La clave es correcta. Falta un paso: abre el bot en Telegram y pulsa Iniciar."), bot,
          h("p", { class: "av__hint" }, "Si no se abre, busca ", name, " en Telegram y escríbele este código: ", code),
          h("p", { class: "av__wait" }, "Esperando a que pulses Iniciar…"),
          button("Usar otra clave", () => { form.cancelled = true; paint(); }, true));
        const form = {
          cancelled: false, failed: "", code: "",
          node: h("div", { class: "av__form" }, token, waiting, action.error, h("div", { class: "av__plain" }, action.submit, resend)),
          fail(message) { form.failed = message; form.cancelled = true; setText(action.error, message); },
          update(channel) {
            const info = channel.telegram || {};
            fields.update(channel);
            if (info.code !== form.code) { form.code = info.code; form.cancelled = false; form.failed = ""; }
            form.waiting = Boolean(info.waiting) && !form.cancelled;
            token.hidden = form.waiting;
            waiting.hidden = !form.waiting;
            action.submit.hidden = form.waiting;
            resend.hidden = form.waiting || !channel.verified;
            action.label(channel.verified ? "Conectar otro bot" : "Conectar");
            if (form.waiting) {
              if (isWeb(info.link)) bot.replaceChildren(linkButton(info.link, "Abrir en Telegram"));
              setText(name, `@${info.bot}`);
              setText(code, info.code || "");
            }
            if (channel.on && channel.error && !form.failed) setText(action.error, channel.error);
          },
        };
        return form;
      },
    };

    /** Mientras se espera a Telegram, pregunta cada poco si ya han pulsado Iniciar. */
    function watchLink() {
      const entry = rows.get("telegram");
      const wanted = entry && entry.channel.on && entry.expanded && entry.form.waiting;
      if (!wanted) { clearTimeout(linkTimer); linkTimer = 0; return; }
      if (linkTimer) return;
      linkTimer = setTimeout(async () => {
        try {
          if (!document.hidden) {
            await load("/channels/telegram/poll", {});
            if (!entry.form.waiting && !entry.form.cancelled && entry.channel.verified) finish(entry);
          }
        } catch (error) {
          if (error.status !== 0) { entry.form.fail(error.message); paint(); }
        } finally {
          linkTimer = 0;
          if (!destroyed) watchLink();
        }
      }, LINK_POLL_MS);
    }

    // Cuándo -----------------------------------------------------------------

    function paintRhythm(active) {
      const single = active.length === 1 && active[0].rhythm.urgent === "now" && active[0].rhythm.normal === active[0].rhythm.info
        && active[0].rhythm.normal !== "off";
      const key = JSON.stringify([single, active.map((channel) => [channel.id, channel.rhythm]), state.fallback]);
      if (key === paint.rhythmKey) return;
      paint.rhythmKey = key;
      const focused = rhythmBox.contains(document.activeElement) ? document.activeElement.dataset.key : "";
      rhythmBox.replaceChildren(single ? segments(active[0]) : grid(active));
      if (focused) rhythmBox.querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus();
    }

    function segments(channel) {
      const name = uid();
      return h("div", { class: "av__grid" },
        h("div", { class: "av__seg", role: "radiogroup", "aria-label": "Ritmo" }, SINGLE.map(([value, text]) =>
          h("label", {}, h("input", { type: "radio", name, "data-key": value, checked: channel.rhythm.normal === value,
            onchange: () => savePreferences({ rhythm: { [channel.id]: { normal: value, info: value } } }) }), h("span", {}, text)))),
        h("p", { class: "av__hint" }, "Lo urgente sale siempre al momento."));
    }

    function select(entries, value, attributes, onchange) {
      const node = h("select", { ...attributes, onchange: () => onchange(node.value) },
        entries.map(([id, text]) => h("option", { value: id }, text)));
      node.value = value;
      return node;
    }

    function grid(active) {
      const head = h("div", { class: "av__gridhead", "aria-hidden": "true" }, h("i"),
        LEVELS.map(([level, text]) => h("span", {}, text, h("small", {}, examples[level]))));
      const lines = active.map((channel) => h("div", { class: "av__gridrow" }, h("b", {}, channel.short_name),
        LEVELS.map(([level, text]) => h("label", {}, h("span", {}, text),
          select(RHYTHMS, channel.rhythm[level], { "data-key": `${channel.id}-${level}`, "aria-label": `${channel.name}, ${text.toLowerCase()}` },
            (value) => savePreferences({ rhythm: { [channel.id]: { [level]: value } } }))))));
      const targets = [["auto", "Otra que funcione"], ...active.map((channel) => [channel.id, channel.short_name]), ["none", "Ninguna"]];
      if (!targets.some(([id]) => id === state.fallback)) {
        const off = state.channels.find((channel) => channel.id === state.fallback);
        targets.splice(-1, 0, [state.fallback, `${off ? off.short_name : state.fallback} (sin activar)`]);
      }
      const fallback = active.length > 1 ? h("label", { class: "av__plain av__fallback" }, h("span", { class: "av__label" }, "Si una vía falla, usar"),
        select(targets, state.fallback, { "data-key": "fallback" }, (value) => savePreferences({ fallback: value }))) : null;
      return h("div", { class: "av__grid" }, head, lines, fallback);
    }

    /** Hora: se guarda al salir del campo, no mientras se teclea. */
    function timeInput(onSave) {
      const input = h("input", { type: "time" });
      let saved = "";
      input.addEventListener("blur", () => {
        if (!input.value) input.value = saved;
        else if (input.value !== saved) onSave(input.value);
      });
      return { input, update(value) { saved = value; if (document.activeElement !== input) input.value = value; } };
    }

    function createDigest() {
      const time = timeInput((value) => savePreferences({ digest_time: value }));
      const weekly = h("span", { class: "av__hint" }, "El semanal sale los lunes.");
      const node = h("label", { class: "av__plain av__digest" }, h("span", { class: "av__label" }, "Hora del resumen"), time.input, weekly);
      return { node, update(active) {
        const used = active.flatMap((channel) => Object.values(channel.rhythm));
        node.hidden = !used.includes("daily") && !used.includes("weekly");
        weekly.hidden = !used.includes("weekly");
        time.update(state.digest_time);
      } };
    }

    function createQuiet() {
      const change = (part) => savePreferences({ quiet: part });
      const row = createRow({ iconName: "moon", name: "No molestar",
        onOpen: () => { quietOpen = !quietOpen; paint(); },
        onToggle: (on) => { quietOpen = on; change({ on }); } });
      const from = timeInput((value) => change({ from: value }));
      const to = timeInput((value) => change({ to: value }));
      const urgent = h("input", { type: "checkbox", onchange: () => change({ urgent_passes: urgent.checked }) });
      row.panel.append(h("div", { class: "av__pair" },
        h("label", { class: "av__field" }, h("span", {}, "Desde"), from.input),
        h("label", { class: "av__field" }, h("span", {}, "Hasta"), to.input)),
        h("label", { class: "av__check" }, urgent, "Lo urgente llega igual"));
      return { row: row.row, fold: row.fold, update() {
        const { on, from: start, to: end, urgent_passes: passes } = state.quiet;
        row.update({ on, expanded: quietOpen,
          text: on ? `De ${start} a ${end}. Lo guardado sale al acabar` : `Guarda los avisos de ${start} a ${end} y los manda al acabar. Enciéndelo para cambiar las horas` });
        from.update(start);
        to.update(end);
        urgent.checked = passes;
      } };
    }

    refresh();
    return { actualizar: refresh, destruir() {
      destroyed = true;
      clearTimeout(linkTimer);
      root.replaceChildren();
      root.classList.remove("av");
    } };
  }

  // --- campana --------------------------------------------------------------

  function campana(root, options = {}) {
    const request = client(options.api);
    const popId = uid();
    let items = [];
    let popup = true;
    let newest = null;      // id más alto ya visto: solo lo posterior salta en pantalla
    let sent = 0;
    let applied = 0;
    let toastTimer = 0;

    root.classList.add("avb");
    applyTheme(root, options.tema);
    const badge = h("span", { class: "avb__n", hidden: true });
    const opener = h("button", { type: "button", class: "avb__btn", "aria-expanded": "false", "aria-controls": popId, onclick: () => toggle(pop.hidden) }, icon("app"), badge);
    const readAll = h("button", { type: "button", onclick: markRead }, "Marcar como leídos");
    const list = h("ul");
    const pop = h("div", { class: "avb__pop is-fixed", id: popId, role: "dialog", "aria-label": "Notificaciones", hidden: true },
      h("header", {}, h("strong", {}, "Notificaciones"), readAll), list);
    const toastBox = h("div", { role: "status" });
    root.replaceChildren(opener, pop, toastBox);
    root.hidden = true;

    const shown = () => !document.hidden && root.parentElement !== null && root.parentElement.getClientRects().length > 0;

    async function refresh() {
      if (!shown()) return;
      const number = ++sent;
      try {
        const [state, inbox] = await Promise.all([request("/state"), request("/inbox")]);
        if (number < applied) return;
        applied = number;
        popup = state.bell.popup;
        root.hidden = !state.bell.on;
        if (root.hidden) toggle(false);
        paint(inbox);
      } catch { /* Sin sesión o sin red: la campana calla y lo intenta en el siguiente turno. */ }
    }

    function paint(inbox) {
      items = inbox.items;
      badge.hidden = !inbox.unread;
      setText(badge, inbox.unread > 99 ? "99+" : String(inbox.unread));
      opener.setAttribute("aria-label", inbox.unread ? `Notificaciones, ${inbox.unread} sin leer` : "Notificaciones");
      readAll.hidden = !inbox.unread;
      const scroll = list.scrollTop;
      list.replaceChildren(...(items.length ? items.map(line) : [h("li", {}, "Todavía no hay avisos.")]));
      list.scrollTop = scroll;
      const highest = Math.max(0, ...items.map((item) => item.id));
      if (newest !== null && highest > newest && popup && !root.hidden && pop.hidden) toast(items.filter((item) => item.id > newest));
      newest = Math.max(newest || 0, highest);
    }

    function line(item) {
      const detail = [item.body.split("\n")[0], item.when].filter(Boolean).join(" · ");
      return h("li", { class: item.unread ? "is-new" : "" },
        h("b", {}, isWeb(item.url) ? link(item.url, item.title) : item.title), h("span", {}, detail));
    }

    function toast(fresh) {
      const first = fresh.reduce((a, b) => (a.id > b.id ? a : b));
      const text = fresh.length > 1 ? `y ${fresh.length - 1} más en la campana` : first.body.split("\n")[0];
      toastBox.replaceChildren(h("div", { class: "avb__toast is-fixed" }, h("b", {}, first.title), h("span", {}, text)));
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => toastBox.replaceChildren(), TOAST_MS);
    }

    async function markRead() {
      if (!items.length) return;
      try {
        await request("/inbox/read", { up_to: Math.max(...items.map((item) => item.id)) });
      } catch { /* Siguen como no leídos: se ve en la propia lista. */ }
      opener.focus({ preventScroll: true });
      refresh();
    }

    /** Posición fija junto al botón y siempre dentro de la ventana: ningún contenedor la corta. */
    function place() {
      const box = opener.getBoundingClientRect();
      const width = pop.offsetWidth;
      const wanted = options.alinear === "izquierda" ? box.left : box.right - width;
      pop.style.left = `${Math.max(8, Math.min(wanted, innerWidth - width - 8))}px`;
      pop.style.top = `${Math.min(box.bottom + 6, Math.max(8, innerHeight - pop.offsetHeight - 8))}px`;
    }

    function toggle(open) {
      if (pop.hidden === !open) return;
      pop.hidden = !open;
      opener.setAttribute("aria-expanded", String(open));
      if (open) { toastBox.replaceChildren(); place(); }
    }

    const onPointer = (event) => { if (!root.contains(event.target)) toggle(false); };
    const onKey = (event) => {
      if (event.key !== "Escape" || pop.hidden) return;
      toggle(false);
      opener.focus({ preventScroll: true });
    };
    const onResize = () => { if (pop.hidden) refreshIfNew(); else place(); };
    /** Al girar o ensanchar puede pasar a verse una campana que aún no había preguntado nada. */
    const refreshIfNew = () => { if (newest === null) refresh(); };

    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    document.addEventListener(CHANGED, refresh);
    document.addEventListener("visibilitychange", refresh);
    addEventListener("resize", onResize);
    const timer = setInterval(refresh, (options.intervalo || 30) * 1000);
    refresh();
    return { actualizar: refresh, destruir() {
      clearInterval(timer);
      clearTimeout(toastTimer);
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
      document.removeEventListener(CHANGED, refresh);
      document.removeEventListener("visibilitychange", refresh);
      removeEventListener("resize", onResize);
      root.replaceChildren();
      root.classList.remove("avb");
    } };
  }

  // --- arranque -------------------------------------------------------------

  function autostart() {
    for (const node of document.querySelectorAll("[data-notificaciones]")) {
      const data = node.dataset;
      if (data.notificaciones === "campana") campana(node, { api: data.api, alinear: data.alinear });
      else menu(node, { api: data.api, titulo: data.titulo, ejemplos: Object.fromEntries(
        [["urgent", data.ejemploUrgent], ["normal", data.ejemploNormal], ["info", data.ejemploInfo]].filter(([, text]) => text)) });
    }
  }

  window.Notificaciones = { menu, campana };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", autostart);
  else autostart();
})();
