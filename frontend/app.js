/* Group Trip Planner frontend (owner: Adriana). Plain JS, no build step.
 *
 * Session model (contract section 6): no login. Joining returns a memberId that
 * we keep in localStorage and send as the X-Member-Id header on every call.
 * All user-provided text is inserted with textContent (never innerHTML) to avoid XSS.
 */
(() => {
  "use strict";

  const API = ((window.TRIPPLANNER_CONFIG || {}).apiBaseUrl || "/api").replace(/\/$/, "");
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

  // ------------------------------------------------------------ sessions (localStorage)
  const store = {
    all() {
      try { return JSON.parse(localStorage.getItem("tp.sessions") || "{}"); } catch { return {}; }
    },
    get(tripId) { return this.all()[tripId]; },
    set(tripId, data) {
      const all = this.all();
      all[tripId] = { ...(all[tripId] || {}), ...data };
      try { localStorage.setItem("tp.sessions", JSON.stringify(all)); } catch { /* private mode */ }
    },
  };

  // ------------------------------------------------------------ API client
  let currentTrip = null;

  async function api(method, path, body) {
    const headers = { "content-type": "application/json" };
    const session = currentTrip && store.get(currentTrip);
    if (session) headers["x-member-id"] = session.memberId;
    const resp = await fetch(API + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    let data = {};
    try { data = await resp.json(); } catch { /* empty body */ }
    if (!resp.ok) throw new Error(data.error || `Request failed (${resp.status})`);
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
  }

  async function busy(button, fn) {
    button.disabled = true;
    try { await fn(); } catch (e) { toast(e.message, true); } finally { button.disabled = false; }
  }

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
    const trips = Object.entries(store.all());
    $("#my-trips").hidden = trips.length === 0;
    const list = $("#my-trips-list");
    list.replaceChildren(...trips.map(([id, s]) =>
      el("li", {}, el("a", { href: `?trip=${encodeURIComponent(id)}`, text: `${s.destination || "Trip"} · as ${s.name}` }))));
  }

  $("#form-create").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = ev.target;
    busy(f.querySelector("button"), async () => {
      const body = { creatorName: f.creatorName.value, destination: f.destination.value,
                     startDate: f.startDate.value, endDate: f.endDate.value };
      const res = await api("POST", "/trips", body);
      store.set(res.tripId, { memberId: res.memberId, name: body.creatorName, destination: res.destination });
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
      store.set(tripId, { memberId: res.memberId, name: f.name.value, destination: res.destination });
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
      toast(e.message, true);
    }
  }

  function renderTrip(s) {
    show("view-trip");
    $("#trip-title").textContent = s.destination;
    $("#trip-dates").textContent = `${s.startDate} → ${s.endDate}`;
    const status = $("#trip-status");
    status.textContent = s.status;
    status.className = `pill ${s.status}`;
    store.set(s.tripId, { destination: s.destination });

    $("#invite-card").hidden = !s.isCreator;
    if (s.isCreator && s.inviteLink) {
      // The API knows the public URL; locally we build it from the current page.
      const link = s.inviteLink.startsWith("http")
        ? s.inviteLink
        : `${location.origin}${location.pathname}?trip=${s.tripId}&token=${s.inviteToken}`;
      $("#invite-link").value = link;
    }

    $("#submitted-count").textContent = `(${s.submittedCount}/${s.members.length} ready)`;
    $("#members").replaceChildren(...s.members.map((m) =>
      el("li", { class: m.submitted ? "done" : "" },
        el("span", { class: "avatar", text: (m.name || "?").slice(0, 1).toUpperCase() }),
        el("span", { text: m.name + (m.memberId === s.me.memberId ? " (you)" : "") }),
        m.isCreator ? el("span", { class: "tag", text: "organiser" }) : null,
        el("span", { class: "check", text: m.submitted ? "✓ ready" : "…answering" }))));

    const hasItinerary = !!s.itinerary;
    $("#prefs").hidden = s.me.submitted || s.status === "generating" || hasItinerary;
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
    }

    $("#itinerary").hidden = !hasItinerary || s.status === "generating";
    if (hasItinerary) renderItinerary(s);
    $("#btn-regenerate").hidden = !(s.isCreator && hasItinerary && s.status !== "generating");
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
        toast("Preferences saved" + (extra ? ` (${extra})` : ""));
        loadTrip();
      });
    },
  };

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
    const params = new URLSearchParams(location.search);
    const tripId = params.get("trip");
    if (!tripId) return renderHome();
    currentTrip = tripId;
    if (store.get(tripId)) return loadTrip();
    if (params.get("token")) return show("view-join");
    toast("You are not a member of this trip on this device", true);
    return renderHome();
  }

  route();
})();
