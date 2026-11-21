/* Group Trip Planner frontend (owner: Adriana). Plain JS, no build step.
 *
 * Session model: every traveller has an Amazon Cognito account (email + password).
 * We talk to Cognito directly (SignUp / ConfirmSignUp / InitiateAuth), keep the tokens
 * in localStorage and send the ID token as "Authorization: Bearer ..." on every API call.
 * API Gateway verifies it before our Lambda runs; the Lambda only decides which trips you can use.
 * All user-provided text is inserted with textContent (never innerHTML) to avoid XSS.
 */
(() => {
  "use strict";

  const CONFIG = window.TRIPPLANNER_CONFIG || {};
  const API = (CONFIG.apiBaseUrl || "/api").replace(/\/$/, "");
  const COGNITO = CONFIG.cognito || {};
  const POLL_MS = 3000;

  const CATEGORIES = [
    ["food", "🍽️", "Food"],
    ["culture_museums", "🎨", "Museums & culture"],
    ["history_landmarks", "🏛️", "History & landmarks"],
    ["nightlife", "🌙", "Nightlife"],
    ["nature_outdoors", "🌳", "Nature & outdoors"],
    ["beaches", "🏖️", "Beaches"],
    ["shopping", "🛍️", "Shopping"],
    ["local_experience", "🧭", "Local experiences"],
  ];
  const CAT = Object.fromEntries(CATEGORIES.map(([k, e, l]) => [k, { emoji: e, label: l }]));
  const TIMES = [["morning", "Morning"], ["afternoon", "Afternoon"], ["evening", "Evening"]];

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    Object.entries(props).forEach(([k, v]) => {
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    });
    children.flat().forEach((c) => c != null && node.append(c));
    return node;
  };

  // ------------------------------------------------------------ Amazon Cognito (no SDK, plain fetch)
  const auth = {
    KEY: "tp.auth",
    session() {
      try { return JSON.parse(localStorage.getItem(this.KEY) || "null"); } catch { return null; }
    },
    save(result, email) {
      const old = this.session() || {};
      const s = {
        email: email || old.email,
        idToken: result.IdToken,
        refreshToken: result.RefreshToken || old.refreshToken,   // refresh calls do not return a new one
        expiresAt: Date.now() + (result.ExpiresIn || 3600) * 1000,
      };
      try { localStorage.setItem(this.KEY, JSON.stringify(s)); } catch { /* private mode */ }
      return s;
    },
    signOut() {
      try { localStorage.removeItem(this.KEY); } catch { /* ignore */ }
    },
    claims() {
      const s = this.session();
      if (!s) return {};
      try {
        const part = s.idToken.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
        return JSON.parse(decodeURIComponent(escape(atob(part))));
      } catch { return {}; }
    },
    async call(action, body) {
      const endpoint = COGNITO.endpoint || `https://cognito-idp.${COGNITO.region}.amazonaws.com/`;
      const resp = await fetch(endpoint, {
        method: "POST",
        headers: { "content-type": "application/x-amz-json-1.1",
                   "x-amz-target": `AWSCognitoIdentityProviderService.${action}` },
        body: JSON.stringify({ ClientId: COGNITO.clientId, ...body }),
      });
      let data = {};
      try { data = await resp.json(); } catch { /* empty body */ }
      if (!resp.ok) {
        const err = new Error(data.message || data.Message || `Sign-in service error (${resp.status})`);
        err.code = (data.__type || "").split("#").pop();
        throw err;
      }
      return data;
    },
    signUp(email, password) {
      return this.call("SignUp", { Username: email, Password: password,
                                   UserAttributes: [{ Name: "email", Value: email }] });
    },
    confirm(email, code) {
      return this.call("ConfirmSignUp", { Username: email, ConfirmationCode: code });
    },
    resend(email) {
      return this.call("ResendConfirmationCode", { Username: email });
    },
    async signIn(email, password) {
      const res = await this.call("InitiateAuth", { AuthFlow: "USER_PASSWORD_AUTH",
                                                    AuthParameters: { USERNAME: email, PASSWORD: password } });
      return this.save(res.AuthenticationResult, email);
    },
    // Valid ID token (refreshed if it expires within a minute) or null if the user must sign in again.
    async token() {
      const s = this.session();
      if (!s) return null;
      if (s.expiresAt - 60000 > Date.now()) return s.idToken;
      try {
        const res = await this.call("InitiateAuth", { AuthFlow: "REFRESH_TOKEN_AUTH",
                                                      AuthParameters: { REFRESH_TOKEN: s.refreshToken } });
        return this.save(res.AuthenticationResult).idToken;
      } catch {
        this.signOut();
        return null;
      }
    },
  };

  // ------------------------------------------------------------ API client
  let currentTrip = null;

  async function api(method, path, body) {
    const token = await auth.token();
    if (!token) {
      showAuth();
      throw new Error("Please sign in again");
    }
    const headers = { "content-type": "application/json", authorization: `Bearer ${token}` };
    const resp = await fetch(API + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    let data = {};
    try { data = await resp.json(); } catch { /* empty body */ }
    if (resp.status === 401) {          // token rejected by API Gateway (expired, revoked, wrong pool)
      auth.signOut();
      showAuth();
    }
    if (!resp.ok) {
      const err = new Error(data.error || data.message || `Request failed (${resp.status})`);
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function toast(message, isError = false) {
    const t = $("#toast");
    t.textContent = message;
    t.className = "toast" + (isError ? " error" : "");
    t.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { t.hidden = true; }, 3500);
  }

  function show(viewId) {
    $$(".view").forEach((v) => { v.hidden = v.id !== viewId; });
    const signedIn = !!auth.session();
    $("#user-box").hidden = !signedIn;
    if (signedIn) $("#user-email").textContent = auth.session().email || "";
  }

  async function busy(button, fn) {
    button.disabled = true;
    try { await fn(); } catch (e) { toast(e.message, true); } finally { button.disabled = false; }
  }

  // ------------------------------------------------------------ AUTH views
  let pendingEmail = "";

  function authPanel(name) {
    ["signin", "signup", "confirm"].forEach((p) => { $(`#form-${p}`).hidden = p !== name; });
    if (name === "confirm") {
      $("#confirm-email").textContent = pendingEmail;
      $("#confirm-local-hint").hidden = !COGNITO.local;
    }
  }

  function showAuth(panel = "signin") {
    clearTimeout(pollTimer);
    show("view-auth");
    $("#auth-invite-hint").hidden = !new URLSearchParams(location.search).get("token");
    authPanel(panel);
  }

  $$("[data-auth]").forEach((b) => b.addEventListener("click", () => authPanel(b.dataset.auth)));

  $("#form-signin").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = ev.target;
    busy(f.querySelector("button[type=submit]"), async () => {
      try {
        await auth.signIn(f.email.value.trim(), f.password.value);
      } catch (e) {
        if (e.code !== "UserNotConfirmedException") throw e;
        pendingEmail = f.email.value.trim();
        await auth.resend(pendingEmail);
        authPanel("confirm");
        return;
      }
      f.reset();
      route();
    });
  });

  $("#form-signup").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = ev.target;
    busy(f.querySelector("button[type=submit]"), async () => {
      pendingEmail = f.email.value.trim();
      await auth.signUp(pendingEmail, f.password.value);
      authPanel("confirm");
    });
  });

  $("#form-confirm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = ev.target;
    busy(f.querySelector("button[type=submit]"), async () => {
      await auth.confirm(pendingEmail, f.code.value.trim());
      const password = $("#form-signup").password.value;
      if (password) {                       // just signed up: sign in straight away
        await auth.signIn(pendingEmail, password);
        $("#form-signup").reset();
        f.reset();
        return route();
      }
      f.reset();
      toast("Email verified, now sign in");
      $("#form-signin").email.value = pendingEmail;
      authPanel("signin");
    });
  });

  $("#btn-resend").addEventListener("click", (e) => busy(e.target, async () => {
    await auth.resend(pendingEmail);
    toast("New code sent");
  }));

  $("#btn-signout").addEventListener("click", () => {
    auth.signOut();
    clearTimeout(pollTimer);
    history.replaceState(null, "", location.pathname);
    showAuth();
  });

  // ------------------------------------------------------------ HOME
  function renderHome() {
    show("view-home");
    const today = new Date();
    const iso = (d) => d.toISOString().slice(0, 10);
    const form = $("#form-create");
    if (!form.startDate.value) {
      const start = new Date(today.getTime() + 7 * 864e5);
      form.startDate.value = iso(start);
      form.endDate.value = iso(new Date(start.getTime() + 2 * 864e5));
    }
    if (!form.creatorName.value) form.creatorName.value = (auth.session()?.email || "").split("@")[0].slice(0, 40);
    loadMyTrips();
  }

  // "My trips" comes from the API (members GSI in DynamoDB), so it is the same on every device.
  async function loadMyTrips() {
    const box = $("#my-trips");
    const list = $("#my-trips-list");
    try {
      const { trips } = await api("GET", "/trips");
      box.hidden = trips.length === 0;
      list.replaceChildren(...trips.map((t) => el("li", { class: "trip-row" },
        el("a", { href: `?trip=${encodeURIComponent(t.tripId)}` },
          el("strong", { text: t.destination }),
          el("span", { class: "muted small", text: ` ${t.startDate} → ${t.endDate} · ${t.isCreator ? "organiser" : `as ${t.name}`}` })),
        el("span", { class: `pill ${t.status}`, text: t.status }))));
    } catch (e) {
      if (e.status !== 401) toast(e.message, true);
    }
  }

  $("#form-create").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = ev.target;
    busy(f.querySelector("button"), async () => {
      const body = { creatorName: f.creatorName.value, destination: f.destination.value,
                     startDate: f.startDate.value, endDate: f.endDate.value, groupSize: Number(f.groupSize.value) };
      const res = await api("POST", "/trips", body);
      location.search = `?trip=${res.tripId}`;
    });
  });

  // ------------------------------------------------------------ JOIN
  $("#form-join").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = ev.target;
    const params = new URLSearchParams(location.search);
    busy(f.querySelector("button"), async () => {
      const tripId = params.get("trip");
      const res = await api("POST", `/trips/${encodeURIComponent(tripId)}/join`, { name: f.name.value, token: params.get("token") });
      location.search = `?trip=${tripId}`;
    });
  });

  // ------------------------------------------------------------ TRIP dashboard
  let pollTimer = null;
  let lastState = null;

  async function loadTrip() {
    try {
      const state = await api("GET", `/trips/${encodeURIComponent(currentTrip)}`);
      lastState = state;
      renderTrip(state);
      const keepPolling = state.status === "generating" || (state.status === "collecting" && state.me.submitted);
      clearTimeout(pollTimer);
      if (keepPolling) pollTimer = setTimeout(loadTrip, POLL_MS);
    } catch (e) {
      if (e.status === 401) return;                       // already sent back to the sign-in screen
      if (e.status === 403 && new URLSearchParams(location.search).get("token")) {
        const f = $("#form-join");                        // signed in, not a member yet: join with the link
        if (!f.name.value) f.name.value = (auth.session()?.email || "").split("@")[0].slice(0, 40);
        return show("view-join");
      }
      toast(e.message, true);
      if (e.status === 403 || e.status === 404) renderHome();
    }
  }

  function renderTrip(s) {
    show("view-trip");
    $("#trip-title").textContent = s.destination;
    $("#trip-dates").textContent = `${s.startDate} → ${s.endDate}`;
    const status = $("#trip-status");
    status.textContent = s.status;
    status.className = `pill ${s.status}`;

    $("#invite-card").hidden = !s.isCreator;
    if (s.isCreator && s.inviteLink) {
      // The API knows the public URL; locally we build it from the current page.
      const link = s.inviteLink.startsWith("http")
        ? s.inviteLink
        : `${location.origin}${location.pathname}?trip=${s.tripId}&token=${s.inviteToken}`;
      $("#invite-link").value = link;
    }

    $("#submitted-count").textContent = `(${s.submittedCount}/${s.groupSize || s.members.length} ready)`;
    // Trip-complete e-mail (Amazon SNS). Trips created before groupSize existed show nothing.
    const emailHint = $("#email-hint");
    emailHint.hidden = !s.groupSize;
    emailHint.textContent = s.emailSent
      ? "📧 The final itinerary has been emailed to the whole group."
      : `📧 When all ${s.groupSize} travellers have answered, the itinerary is created automatically and emailed to everyone. ` +
        "Confirm the “AWS Notification - Subscription Confirmation” email in your inbox to receive it.";
    $("#members").replaceChildren(...s.members.map((m) =>
      el("li", { class: m.submitted ? "done" : "" },
        el("span", { class: "avatar", text: (m.name || "?").slice(0, 1).toUpperCase() }),
        el("span", { text: m.name + (m.memberId === s.me.memberId ? " (you)" : "") }),
        m.isCreator ? el("span", { class: "tag", text: "organiser" }) : null,
        m.profile ? el("span", { class: "profile", title: "Traveller profile (K-Means on Amazon SageMaker)",
                                 text: `${m.profile.emoji} ${m.profile.name}` }) : null,
        el("span", { class: "check", text: m.submitted ? "✓ ready" : "…answering" }))));
    renderGroupProfiles(s.members);

    const hasItinerary = !!s.itinerary;
    // With a group size, an early itinerary is a preview: whoever has not answered can still answer
    // (the last answer regenerates it and e-mails the group). Old trips keep the previous behaviour.
    $("#prefs").hidden = s.me.submitted || s.status === "generating" || (hasItinerary && !s.groupSize);
    if (!$("#prefs").hidden && !wizard.started) wizard.start();

    $("#generating").hidden = s.status !== "generating";
    const waiting = $("#waiting");
    waiting.hidden = !(s.me.submitted && !hasItinerary && s.status !== "generating");
    if (!waiting.hidden) {
      const need = Math.max(0, 2 - s.submittedCount);
      let text = s.status === "failed" ? `Generation failed: ${s.error || "unknown error"}. ` : "";
      text += need > 0
        ? `Waiting for at least ${need} more traveller${need > 1 ? "s" : ""} to answer.`
        : s.isCreator ? "Enough answers! Generate now or wait for the rest of the group." : "Waiting for the organiser to generate the itinerary.";
      $("#waiting-text").textContent = text;
      $("#btn-generate").hidden = !s.isCreator;
      $("#btn-generate").disabled = !s.canGenerate;
      renderForecast(s);
    }

    $("#itinerary").hidden = !hasItinerary || s.status === "generating";
    if (hasItinerary) renderItinerary(s);
    $("#btn-regenerate").hidden = !(s.isCreator && hasItinerary && s.status !== "generating");
  }

  // SageMaker: warning before generating (shown only to the organiser)
  function renderForecast(s) {
    let box = $("#forecast");
    if (!box) {
      box = el("p", { id: "forecast", class: "forecast" });
      $("#waiting-text").after(box);
    }
    const f = s.satisfactionForecast;
    box.hidden = !(s.isCreator && f);
    if (box.hidden) return;
    const pct = Math.round(f.minSatisfaction * 100);
    box.className = `forecast ${f.level}`;
    box.textContent = {
      low: `⚠️ Your tastes are quite different: the least happy traveller would be around ${pct}%. Expect some compromises.`,
      medium: `🙂 Reasonable match: the least happy traveller would be around ${pct}%.`,
      high: `🎉 Great match! Even the least happy traveller would be around ${pct}%.`,
    }[f.level] + " (predicted with Amazon SageMaker)";
  }

  $("#btn-copy").addEventListener("click", async () => {
    const link = $("#invite-link").value;
    try { await navigator.clipboard.writeText(link); toast("Invite link copied"); }
    catch { $("#invite-link").select(); toast("Select the link and copy it"); }
  });

  const generate = (button) => busy(button, async () => {
    await api("POST", `/trips/${encodeURIComponent(currentTrip)}/generate`, {});
    toast("Generating… this takes a few seconds");
    loadTrip();
  });
  $("#btn-generate").addEventListener("click", (e) => generate(e.target));
  $("#btn-regenerate").addEventListener("click", (e) => generate(e.target));

  // ------------------------------------------------------------ preferences wizard
  const wizard = {
    started: false,
    step: 1,
    interests: Object.fromEntries(CATEGORIES.map(([k]) => [k, 5])),
    pace: "moderate",
    budget: "medium",
    places: [],
    index: 0,
    swipes: new Map(),

    start() {
      this.started = true;
      const box = $("#sliders");
      box.replaceChildren(...CATEGORIES.map(([key, emoji, label]) => {
        const value = el("output", { text: String(this.interests[key]) });
        const input = el("input", { type: "range", min: "0", max: "10", step: "1", value: String(this.interests[key]),
          "aria-label": label,
          oninput: (e) => { this.interests[key] = Number(e.target.value); value.textContent = e.target.value; } });
        return el("label", { class: "slider" }, el("span", { text: `${emoji} ${label}` }), input, value);
      }));
      $$(".segmented").forEach((seg) => {
        const name = seg.dataset.name;
        $$("button", seg).forEach((b) => {
          b.classList.toggle("active", b.dataset.value === this[name]);
          b.onclick = () => { this[name] = b.dataset.value; $$("button", seg).forEach((x) => x.classList.toggle("active", x === b)); };
        });
      });
      $$("#prefs .next").forEach((b) => { b.onclick = () => this.go(this.step + 1); });
      $$("#prefs .back").forEach((b) => { b.onclick = () => this.go(this.step - 1); });
      this.go(1);
    },

    go(step) {
      this.step = Math.min(4, Math.max(1, step));
      $$("#prefs .step").forEach((s) => { s.hidden = Number(s.dataset.step) !== this.step; });
      $$("#prefs .steps li").forEach((li) => li.classList.toggle("active", Number(li.dataset.step) <= this.step));
      if (this.step === 3) this.loadPlaces();
    },

    async loadPlaces() {
      if (this.places.length) return this.renderCard();
      $("#swipe-loading").hidden = false;
      $("#swipe-area").hidden = true;
      for (let attempt = 0; attempt < 10; attempt++) {
        try {
          const res = await api("GET", `/places?tripId=${encodeURIComponent(currentTrip)}`);
          if (res.status === "ready") { this.places = res.places; break; }
        } catch (e) { toast(e.message, true); break; }
        await new Promise((r) => setTimeout(r, 2000));
      }
      $("#swipe-loading").hidden = true;
      $("#swipe-area").hidden = false;
      this.renderCard();
    },

    renderCard() {
      const card = $("#swipe-card");
      const p = this.places[this.index];
      $("#swipe-progress").textContent = this.places.length ? `(${Math.min(this.index + 1, this.places.length)}/${this.places.length})` : "";
      $$("#swipe-area .swipe-buttons button").forEach((b) => { b.disabled = !p; });
      if (!p) {
        card.replaceChildren(el("p", { class: "center", text: this.places.length ? "All done! 🎉 Continue to the last step." : "No places available yet — you can skip this step." }));
        return;
      }
      const c = CAT[p.category] || { emoji: "📍", label: p.category };
      card.replaceChildren(
        el("span", { class: `chip cat-${p.category}`, text: `${c.emoji} ${c.label}` }),
        el("h4", { text: p.name }),
        el("p", { text: p.description || "No description available." }),
        el("p", { class: "muted small", text: [p.rating ? `★ ${p.rating}` : null, p.durationMin ? `~${p.durationMin} min` : null,
          p.priceLevel ? "€".repeat(p.priceLevel) : null].filter(Boolean).join(" · ") }));
    },

    swipe(liked) {
      const p = this.places[this.index];
      if (!p) return;
      if (liked !== null) this.swipes.set(p.id, liked);
      this.index += 1;
      this.renderCard();
    },

    async submit(button) {
      const body = {
        interests: this.interests, pace: this.pace, budget: this.budget,
        swipes: [...this.swipes].map(([placeId, liked]) => ({ placeId, liked })),
        freeText: $("#free-text").value.trim(),
      };
      await busy(button, async () => {
        const res = await api("POST", `/trips/${encodeURIComponent(currentTrip)}/preferences`, body);
        const parsed = res.freeTextParsed || {};
        const extra = [parsed.must?.length ? `must: ${parsed.must.join(", ")}` : "", parsed.avoid?.length ? `avoid: ${parsed.avoid.join(", ")}` : ""]
          .filter(Boolean).join(" · ");
        const you = res.profile ? ` · you're a ${res.profile.emoji} ${res.profile.name}` : "";
        toast("Preferences saved" + (extra ? ` (${extra})` : "") + you);
        loadTrip();
      });
    },
  };

  // "Your group: 2 × 🍝 Foodie · 1 × 🏖️ Beach lover" from the profiles the model assigned
  function renderGroupProfiles(members) {
    let box = $("#group-profiles");
    if (!box) {
      box = el("p", { id: "group-profiles", class: "hint" });
      $("#members").after(box);
    }
    const counts = new Map();
    members.forEach((m) => {
      if (!m.profile) return;
      const key = `${m.profile.emoji} ${m.profile.name}`;
      counts.set(key, (counts.get(key) || 0) + 1);
    });
    box.hidden = counts.size < 1;
    if (box.hidden) return;
    const parts = [...counts.entries()].sort((a, b) => b[1] - a[1]).map(([k, n]) => `${n} × ${k}`);
    box.textContent = `Your group: ${parts.join(" · ")} (profiles learned with Amazon SageMaker)`;
  }

  $("#btn-like").addEventListener("click", () => wizard.swipe(true));
  $("#btn-dislike").addEventListener("click", () => wizard.swipe(false));
  $("#btn-skip").addEventListener("click", () => wizard.swipe(null));
  $("#btn-submit-prefs").addEventListener("click", (e) => wizard.submit(e.target));
  document.addEventListener("keydown", (e) => {
    if ($("#prefs").hidden || wizard.step !== 3) return;
    if (e.key === "ArrowRight") wizard.swipe(true);
    if (e.key === "ArrowLeft") wizard.swipe(false);
  });

  // ------------------------------------------------------------ itinerary
  function renderItinerary(s) {
    const it = s.itinerary;
    const places = s.placeDetails || {};
    const names = Object.fromEntries(s.members.map((m) => [m.memberId, m.name]));
    $("#it-summary").textContent = it.summary || "";
    $("#it-score").textContent = `${Math.round((it.groupScore || 0) * 100)}%`;

    const sat = it.memberSatisfaction || {};
    $("#it-satisfaction").replaceChildren(...Object.entries(sat).map(([id, v]) =>
      el("div", { class: "bar-row" },
        el("span", { class: "bar-name", text: names[id] || id }),
        el("span", { class: "bar" }, el("span", { class: "bar-fill", style: `width:${Math.round(v * 100)}%` })),
        el("span", { class: "bar-value", text: `${Math.round(v * 100)}%` }))));

    $("#it-tradeoffs").replaceChildren(...(it.tradeoffs || []).map((t) => el("li", { text: t })));

    $("#it-days").replaceChildren(...it.days.map((day) => {
      const blocks = TIMES.map(([key, label]) => {
        const items = day.items.filter((i) => i.time === key);
        if (!items.length) return null;
        return el("div", { class: "slot" },
          el("p", { class: "slot-label", text: label }),
          ...items.map((item) => {
            const p = places[item.placeId] || { name: item.placeId, category: "" };
            const c = CAT[p.category] || { emoji: "📍", label: "" };
            const query = encodeURIComponent(`${p.name}, ${s.destination}`);
            const map = p.name ? el("a", { class: "map-link", target: "_blank", rel: "noopener",
              href: `https://www.openstreetmap.org/search?query=${query}`, text: "map ↗" }) : null;
            return el("div", { class: "activity" },
              el("div", { class: "activity-head" },
                el("span", { class: "emoji", text: c.emoji }),
                el("strong", { text: p.name }),
                map),
              el("p", { text: item.description }));
          }));
      });
      const km = day.distanceKm != null ? ` · ~${day.distanceKm} km between stops` : "";
      return el("div", { class: "card day" }, el("h3", { text: `Day ${day.day}` }, el("span", { class: "muted small", text: km })), ...blocks);
    }));

    const meta = s.itineraryMeta || {};
    const mode = { bedrock: "texts written by Amazon Bedrock", fallback: "Bedrock unavailable, rule-based texts", mock: "rule-based texts (LLM disabled)" }[meta.llmMode] || "";
    const failed = s.status === "failed" ? ` · last regeneration failed: ${s.error || "unknown error"}` : "";
    const when = meta.createdAt ? `Generated ${new Date(meta.createdAt * 1000).toLocaleString()}` : "Generated";
    $("#it-meta").textContent = `${when}${mode ? " · " + mode : ""}${failed}`;
  }

  // ------------------------------------------------------------ router
  function route() {
    if (!auth.session()) return showAuth();             // the URL (?trip=&token=) is kept for after sign-in
    const params = new URLSearchParams(location.search);
    const tripId = params.get("trip");
    if (!tripId) return renderHome();
    currentTrip = tripId;
    // Membership lives in DynamoDB, tied to the Cognito user: it works from any device.
    // If the API answers 403 and the URL has an invite token, loadTrip shows the join form.
    return loadTrip();
  }

  route();
})();
