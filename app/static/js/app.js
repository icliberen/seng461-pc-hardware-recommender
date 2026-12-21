(function () {
  "use strict";

  const STATUS_META = {
    compatible: {
      label: "Compatible",
      cls: "status-compatible",
      svg: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6L9 17l-5-5"></path></svg>',
    },
    warning: {
      label: "Check Warning",
      cls: "status-warning",
      svg: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>',
    },
    incompatible: {
      label: "Incompatible",
      cls: "status-incompatible",
      svg: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"></circle><line x1="15" y1="9" x2="9" y2="15"></line><line x1="9" y1="9" x2="15" y2="15"></line></svg>',
    },
    unknown: {
      label: "Awaiting Build",
      cls: "status-unknown",
      svg: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"></circle><path d="M12 16v-4M12 8h.01"></path></svg>',
    },
  };

  function announce(text) {
    const region = document.getElementById("sr-status");
    if (region) {
      region.textContent = text;
    }
  }

  function showToast(message, variant) {
    const container = document.getElementById("app-toast-container");
    if (!container || !window.bootstrap) {
      return;
    }
    const toastEl = document.createElement("div");
    toastEl.className =
      "toast align-items-center text-bg-" + (variant || "dark") + " border-0";
    toastEl.setAttribute("role", "status");

    const flex = document.createElement("div");
    flex.className = "d-flex";

    const body = document.createElement("div");
    body.className = "toast-body";
    body.textContent = message;

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn-close btn-close-white me-2 m-auto";
    closeBtn.setAttribute("data-bs-dismiss", "toast");
    closeBtn.setAttribute("aria-label", "Close");

    flex.appendChild(body);
    flex.appendChild(closeBtn);
    toastEl.appendChild(flex);
    container.appendChild(toastEl);

    const instance = new window.bootstrap.Toast(toastEl, { delay: 4500 });
    toastEl.addEventListener("hidden.bs.toast", function () {
      toastEl.remove();
    });
    instance.show();
  }

  async function parseJsonResponse(response, fallbackMessage) {
    let data = null;
    try {
      data = await response.json();
    } catch (_err) {
      data = null;
    }
    if (!response.ok) {
      const msg = (data && data.message) || fallbackMessage || "Request failed.";
      throw new Error(msg);
    }
    if (data === null) {
      throw new Error(fallbackMessage || "Unexpected non-JSON response.");
    }
    return data;
  }

  function formatMoney(currency, amount) {
    const code = String(currency || "USD").toUpperCase();
    const numeric = Number(amount || 0).toFixed(2);
    if (code === "USD") {
      return "$" + numeric;
    }
    return code + " " + numeric;
  }

  function wireEmailForm(emailForm) {
    if (!emailForm) {
      return;
    }
    const errorBox = document.getElementById("email-build-error");
    const previewBox = document.getElementById("email-preview-box");
    const submitBtn = document.getElementById("email-build-submit-btn");

    emailForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (errorBox) {
        errorBox.classList.add("d-none");
        errorBox.textContent = "";
      }
      if (previewBox) {
        previewBox.classList.add("d-none");
        previewBox.textContent = "";
      }
      if (submitBtn) {
        submitBtn.disabled = true;
      }

      try {
        const response = await fetch(emailForm.action, {
          method: "POST",
          headers: { "X-Requested-With": "fetch" },
          body: new FormData(emailForm),
        });
        const data = await parseJsonResponse(response, "Unable to send build summary.");

        if (previewBox && data.preview) {
          previewBox.textContent =
            "Mode: " +
            String(data.mode || "console").toUpperCase() +
            " -> " +
            data.recipient +
            "\n\n" +
            data.preview;
          previewBox.classList.remove("d-none");
        }
        showToast("Build summary prepared (" + data.mode + " mode).", "success");
        announce("Build summary ready.");
      } catch (err) {
        if (errorBox) {
          errorBox.textContent = err.message;
          errorBox.classList.remove("d-none");
        }
      } finally {
        if (submitBtn) {
          submitBtn.disabled = false;
        }
      }
    });

    const modalEl = document.getElementById("emailBuildModal");
    if (modalEl) {
      modalEl.addEventListener("hidden.bs.modal", function () {
        if (errorBox) {
          errorBox.classList.add("d-none");
        }
        if (previewBox) {
          previewBox.classList.add("d-none");
          previewBox.textContent = "";
        }
      });
    }
  }

  function initBuildsPage() {
    const emailForm = document.getElementById("email-build-form");
    wireEmailForm(emailForm);

    document.querySelectorAll(".open-saved-email-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (!emailForm) {
          return;
        }
        const buildIdInput = emailForm.querySelector('input[name="build_id"]');
        const sessionInput = emailForm.querySelector('input[name="session_id"]');
        if (buildIdInput) {
          buildIdInput.value = btn.getAttribute("data-build-id") || "";
        }
        if (sessionInput) {
          sessionInput.value = "";
        }
      });
    });
  }

  function initChatWorkspace() {
    const stateScript = document.getElementById("initial-state");
    if (!stateScript) {
      return;
    }

    const initialState = JSON.parse(stateScript.textContent || "{}");
    let activeSession = initialState.active_session;
    let sessions = initialState.sessions || [];
    const preferences = initialState.preferences || {};

    const chatStream = document.getElementById("chat-messages");
    const chatForm = document.getElementById("chat-form");
    const chatInput = document.getElementById("chat-input");
    const sendBtn = document.getElementById("chat-send-btn");
    const typingIndicator = document.getElementById("typing-indicator");
    const sessionSelect = document.getElementById("session-select");
    const newChatBtn = document.getElementById("new-chat-btn");
    const deleteChatBtn = document.getElementById("delete-chat-btn");

    const buildNameEl = document.getElementById("build-name");
    const buildUseCaseEl = document.getElementById("build-use-case");
    const buildCompatBadge = document.getElementById("build-compat-badge");
    const buildWattageBadge = document.getElementById("build-wattage-badge");
    const buildEmptyState = document.getElementById("build-empty-state");
    const buildPopulatedState = document.getElementById("build-populated-state");
    const buildPartsList = document.getElementById("build-parts-list");
    const buildTotalPrice = document.getElementById("build-total-price");
    const buildCompatNotes = document.getElementById("build-compat-notes");

    const saveBuildForm = document.getElementById("save-build-form");
    const saveNameInput = document.getElementById("save-build-name-input");
    const saveErrorEl = document.getElementById("save-build-error");
    const saveSubmitBtn = document.getElementById("save-build-submit-btn");
    const emailForm = document.getElementById("email-build-form");
    const prefsModal = document.getElementById("preferencesModal");
    const quickPromptBtns = document.querySelectorAll(".quick-prompt-btn");

    let isBusy = false;
    let isDeleting = false;

    function syncHiddenSessionFields() {
      const sid = String(activeSession.id);
      const prefsForm = prefsModal ? prefsModal.querySelector("form") : null;
      [saveBuildForm, emailForm, prefsForm].forEach(function (form) {
        if (!form) {
          return;
        }
        const field = form.querySelector('input[name="session_id"]');
        if (field) {
          field.value = sid;
        }
      });
    }

    function syncUrlSessionId(sessionId) {
      if (!window.history || !window.history.replaceState) {
        return;
      }
      const url = new URL(window.location.href);
      url.searchParams.delete("build_id");
      url.searchParams.set("session_id", String(sessionId));
      window.history.replaceState({}, "", url.toString());
    }

    function renderSessionOptions() {
      if (!sessionSelect) {
        return;
      }
      sessionSelect.innerHTML = "";
      sessions.forEach(function (item) {
        const option = document.createElement("option");
        option.value = String(item.id);
        option.textContent = item.title;
        if (item.id === activeSession.id) {
          option.selected = true;
        }
        sessionSelect.appendChild(option);
      });
    }

    function createEmptyChatNode() {
      const wrapper = document.createElement("div");
      wrapper.id = "chat-empty-state";
      wrapper.className = "chat-empty-state";
      wrapper.innerHTML =
        '<h1 class="chat-empty-title">Ask for live PC builds, part prices, or bottleneck checks.</h1>' +
        '<p class="chat-empty-subtitle">Every recommendation updates your itemized build panel with server-verified pricing and PSU compatibility checks.</p>' +
        '<div class="starter-chips" role="group" aria-label="Starter hardware prompts">' +
        '<button type="button" class="starter-chip pressable" data-prompt="Build a $1200 1440p gaming PC">Build a $1200 1440p gaming PC</button>' +
        '<button type="button" class="starter-chip pressable" data-prompt="Compare RTX 4070 Super vs RX 7800 XT">Compare RTX 4070 Super vs RX 7800 XT</button>' +
        '<button type="button" class="starter-chip pressable" data-prompt="Best value AM5 motherboard right now">Best value AM5 motherboard right now</button>' +
        '<button type="button" class="starter-chip pressable" data-prompt="Quiet $1600 video editing workstation PC">Quiet $1600 video editing PC</button>' +
        "</div>";
      return wrapper;
    }

    function createMessageElement(message) {
      const row = document.createElement("div");
      const isUser = message.role === "user";
      row.className = "msg-row " + (isUser ? "is-user" : "is-assistant");

      const bubble = document.createElement("div");
      bubble.className = "msg-bubble";
      if (isUser) {
        bubble.textContent = message.content;
      } else {
        bubble.classList.add("msg-markdown");
        bubble.innerHTML = window.renderSafeMarkdown(message.content);
      }
      row.appendChild(bubble);

      const sources = Array.isArray(message.grounding_sources)
        ? message.grounding_sources
        : [];
      if (!isUser && sources.length > 0) {
        const sourcesRow = document.createElement("div");
        sourcesRow.className = "sources-row";
        sourcesRow.setAttribute("aria-label", "Web search sources");

        sources.forEach(function (src) {
          if (!src || !/^https?:\/\//i.test(src.url || "")) {
            return;
          }
          const link = document.createElement("a");
          link.className = "source-pill pressable";
          link.href = src.url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.title = src.title || src.url;
          link.innerHTML =
            '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg>';

          const label = document.createElement("span");
          label.textContent = src.domain ? src.domain + " · " + (src.title || src.domain) : src.title || src.url;
          link.appendChild(label);
          sourcesRow.appendChild(link);
        });
        row.appendChild(sourcesRow);
      }

      return row;
    }

    function renderMessages(messages) {
      if (!chatStream) {
        return;
      }
      chatStream.innerHTML = "";
      if (!messages || messages.length === 0) {
        chatStream.appendChild(createEmptyChatNode());
        return;
      }
      messages.forEach(function (msg) {
        chatStream.appendChild(createMessageElement(msg));
      });
      chatStream.scrollTop = chatStream.scrollHeight;
    }

    function renderBuildPanel(build) {
      if (!build || !Array.isArray(build.parts) || build.parts.length === 0) {
        buildNameEl.textContent = "No build drafted yet";
        buildUseCaseEl.textContent =
          "Ask the advisor for a full PC build to populate parts and pricing.";
        buildCompatBadge.className = "status-badge status-unknown";
        buildCompatBadge.innerHTML =
          STATUS_META.unknown.svg + '<span id="build-compat-text">Awaiting Build</span>';
        buildWattageBadge.textContent = "0W est.";
        buildEmptyState.classList.remove("d-none");
        buildPopulatedState.classList.add("d-none");
        buildPartsList.innerHTML = "";
        return;
      }

      const statusKey = STATUS_META[build.compatibility_status]
        ? build.compatibility_status
        : "unknown";
      const meta = STATUS_META[statusKey];

      buildNameEl.textContent = build.build_name || "Recommended PC Build";
      buildUseCaseEl.textContent = build.use_case || "Custom Hardware Build";
      buildCompatBadge.className = "status-badge " + meta.cls;
      buildCompatBadge.innerHTML =
        meta.svg + '<span id="build-compat-text">' + meta.label + "</span>";
      buildWattageBadge.textContent = String(build.estimated_wattage || 0) + "W est.";

      const currency = build.currency || "USD";
      buildPartsList.innerHTML = "";
      build.parts.forEach(function (part) {
        const li = document.createElement("li");
        li.className = "part-row";

        const main = document.createElement("div");
        main.className = "part-main";

        const cat = document.createElement("span");
        cat.className = "part-category";
        cat.textContent = part.category || "Part";

        const name = document.createElement("span");
        name.className = "part-name";
        name.textContent = part.name || "";

        main.appendChild(cat);
        main.appendChild(name);

        if (part.specs) {
          const specs = document.createElement("span");
          specs.className = "part-specs";
          specs.textContent = part.specs;
          main.appendChild(specs);
        }

        const price = document.createElement("span");
        price.className = "part-price tabular-nums";
        price.textContent = formatMoney(currency, part.price);

        li.appendChild(main);
        li.appendChild(price);
        buildPartsList.appendChild(li);
      });

      buildTotalPrice.textContent = formatMoney(currency, build.total_price);
      buildCompatNotes.textContent = build.compatibility_notes || "";
      buildEmptyState.classList.add("d-none");
      buildPopulatedState.classList.remove("d-none");

      if (saveNameInput && !saveNameInput.value.trim()) {
        saveNameInput.value = build.build_name || "";
      }
    }

    function setBusy(busy) {
      isBusy = busy;
      if (sendBtn) {
        sendBtn.disabled = busy;
        sendBtn.textContent = busy ? "Sending…" : "Send";
      }
      if (chatInput) {
        chatInput.disabled = busy;
      }
      if (sessionSelect) {
        sessionSelect.disabled = busy;
      }
      if (newChatBtn) {
        newChatBtn.disabled = busy;
      }
      if (deleteChatBtn) {
        deleteChatBtn.disabled = busy;
      }
      quickPromptBtns.forEach(function (btn) {
        btn.disabled = busy;
      });
      if (typingIndicator) {
        typingIndicator.classList.toggle("d-none", !busy);
      }
    }

    async function sendPrompt(promptText) {
      const trimmed = String(promptText || "").trim();
      if (!trimmed || isBusy) {
        return;
      }

      const requestSessionId = activeSession.id;
      const emptyNode = document.getElementById("chat-empty-state");
      if (emptyNode) {
        emptyNode.remove();
      }

      const userBubble = createMessageElement({
        role: "user",
        content: trimmed,
        grounding_sources: [],
      });
      chatStream.appendChild(userBubble);
      chatStream.scrollTop = chatStream.scrollHeight;
      if (chatInput) {
        chatInput.value = "";
        chatInput.style.height = "auto";
      }

      setBusy(true);
      announce("Searching hardware prices and preparing response.");

      try {
        const response = await fetch("/api/v1/sessions/" + requestSessionId + "/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: trimmed, preferences: preferences }),
        });
        const data = await parseJsonResponse(response, "Advisor request failed.");

        sessions = sessions.map(function (item) {
          return item.id === requestSessionId ? data.session : item;
        });

        if (activeSession.id === requestSessionId) {
          activeSession = {
            ...data.session,
            messages: (activeSession.messages || []).concat([
              data.user_message,
              data.assistant_message,
            ]),
          };
          renderSessionOptions();
          chatStream.appendChild(createMessageElement(data.assistant_message));
          chatStream.scrollTop = chatStream.scrollHeight;

          if (data.build_updated || data.current_build) {
            if (saveNameInput && data.build_updated && data.current_build) {
              saveNameInput.value = data.current_build.build_name || "";
            }
            renderBuildPanel(data.current_build);
          }
        }
        announce("Advisor response received.");
      } catch (err) {
        if (activeSession.id === requestSessionId) {
          userBubble.remove();
          if ((activeSession.messages || []).length === 0 && !document.getElementById("chat-empty-state")) {
            chatStream.appendChild(createEmptyChatNode());
          }
          if (chatInput) {
            chatInput.value = trimmed;
            chatInput.style.height = "auto";
            chatInput.style.height = Math.min(chatInput.scrollHeight, 160) + "px";
          }
        }
        showToast(err.message || "Could not reach advisor.", "danger");
        announce("Error: " + (err.message || "Request failed."));
      } finally {
        setBusy(false);
        if (chatInput) {
          chatInput.focus();
        }
      }
    }

    async function switchSession(sessionId) {
      const response = await fetch("/api/v1/sessions/" + sessionId);
      const data = await parseJsonResponse(response, "Unable to load session.");
      activeSession = data.session;
      syncHiddenSessionFields();
      syncUrlSessionId(activeSession.id);
      if (saveNameInput) {
        saveNameInput.value = activeSession.current_build
          ? activeSession.current_build.build_name || ""
          : "";
      }
      renderMessages(activeSession.messages || []);
      renderBuildPanel(activeSession.current_build);
    }

    if (chatForm) {
      chatForm.addEventListener("submit", function (event) {
        event.preventDefault();
        sendPrompt(chatInput.value);
      });
    }

    if (chatInput) {
      chatInput.addEventListener("input", function () {
        chatInput.style.height = "auto";
        chatInput.style.height = Math.min(chatInput.scrollHeight, 160) + "px";
      });
      chatInput.addEventListener("keydown", function (event) {
        if (event.key === "Enter" && !event.shiftKey) {
          event.preventDefault();
          sendPrompt(chatInput.value);
        }
      });
    }

    if (chatStream) {
      chatStream.addEventListener("click", function (event) {
        const chip = event.target.closest(".starter-chip");
        if (chip) {
          sendPrompt(chip.getAttribute("data-prompt"));
        }
      });
    }

    quickPromptBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        const drawerEl = document.getElementById("buildDrawer");
        const drawer =
          drawerEl && window.bootstrap
            ? window.bootstrap.Offcanvas.getInstance(drawerEl)
            : null;
        if (drawer) {
          drawer.hide();
        }
        sendPrompt(btn.getAttribute("data-prompt"));
      });
    });

    if (sessionSelect) {
      sessionSelect.addEventListener("change", function () {
        switchSession(Number(sessionSelect.value)).catch(function (err) {
          showToast(err.message, "danger");
        });
      });
    }

    if (newChatBtn) {
      newChatBtn.addEventListener("click", async function () {
        try {
          const response = await fetch("/api/v1/sessions", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({}),
          });
          const data = await parseJsonResponse(response, "Could not create chat.");
          sessions.unshift(data.session);
          activeSession = { ...data.session, messages: [] };
          renderSessionOptions();
          syncHiddenSessionFields();
          syncUrlSessionId(activeSession.id);
          if (saveNameInput) {
            saveNameInput.value = "";
          }
          renderMessages([]);
          renderBuildPanel(null);
          announce("Started a new chat session.");
        } catch (err) {
          showToast(err.message, "danger");
        }
      });
    }

    if (deleteChatBtn) {
      deleteChatBtn.addEventListener("click", async function () {
        if (isDeleting || isBusy) {
          return;
        }
        isDeleting = true;
        deleteChatBtn.disabled = true;
        try {
          const removedId = activeSession.id;
          const response = await fetch("/api/v1/sessions/" + removedId, {
            method: "DELETE",
          });
          if (!response.ok) {
            throw new Error("Could not delete session.");
          }
          sessions = sessions.filter(function (item) {
            return item.id !== removedId;
          });
          if (sessions.length === 0) {
            const createResp = await fetch("/api/v1/sessions", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({}),
            });
            const created = await parseJsonResponse(
              createResp,
              "Could not create a replacement chat session."
            );
            sessions = [created.session];
          }
          renderSessionOptions();
          await switchSession(sessions[0].id);
          showToast("Chat session deleted.", "secondary");
        } catch (err) {
          showToast(err.message, "danger");
        } finally {
          isDeleting = false;
          deleteChatBtn.disabled = isBusy;
        }
      });
    }

    if (saveBuildForm) {
      saveBuildForm.addEventListener("submit", async function (event) {
        event.preventDefault();
        if (saveErrorEl) {
          saveErrorEl.classList.add("d-none");
          saveErrorEl.textContent = "";
        }
        if (saveSubmitBtn) {
          saveSubmitBtn.disabled = true;
        }
        try {
          const response = await fetch(saveBuildForm.action, {
            method: "POST",
            headers: { "X-Requested-With": "fetch" },
            body: new FormData(saveBuildForm),
          });
          const data = await parseJsonResponse(response, "Could not save build.");
          const badge = document.getElementById("nav-saved-count");
          if (badge && typeof data.saved_builds_count === "number") {
            badge.textContent = String(data.saved_builds_count);
          }
          const modalEl = document.getElementById("saveBuildModal");
          if (modalEl && window.bootstrap) {
            const modal = window.bootstrap.Modal.getOrCreateInstance(modalEl);
            modal.hide();
          }
          showToast("Saved '" + data.build.name + "' to Saved Builds.", "success");
          announce("Build saved.");
        } catch (err) {
          if (saveErrorEl) {
            saveErrorEl.textContent = err.message;
            saveErrorEl.classList.remove("d-none");
          }
        } finally {
          if (saveSubmitBtn) {
            saveSubmitBtn.disabled = false;
          }
        }
      });
    }

    wireEmailForm(emailForm);
    syncHiddenSessionFields();
    renderSessionOptions();
    renderMessages(activeSession.messages || []);
    renderBuildPanel(activeSession.current_build);
  }

  document.addEventListener("DOMContentLoaded", function () {
    const main = document.getElementById("main-content");
    if (!main) {
      return;
    }
    const page = main.getAttribute("data-page");
    if (page === "chat") {
      initChatWorkspace();
    } else if (page === "builds") {
      initBuildsPage();
    }
  });
})();
