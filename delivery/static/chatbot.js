(function () {
    'use strict';

    const root = document.getElementById('jobify-chatbot-root');
    if (!root) {
        return;
    }

    const statusUrl = root.dataset.statusUrl;
    const messageUrl = root.dataset.messageUrl;

    const fab = document.getElementById('jobify-chat-fab');
    const panel = document.getElementById('jobify-chat-panel');
    const closeBtn = document.getElementById('jobify-chat-close');
    const clearBtn = document.getElementById('jobify-chat-clear');
    const messagesEl = document.getElementById('jobify-chat-messages');
    const suggestionsEl = document.getElementById('jobify-chat-suggestions');
    const bannerEl = document.getElementById('jobify-chat-banner');
    const statusTextEl = document.getElementById('jobify-chat-status-text');
    const statusDotEl = document.getElementById('jobify-chat-status-dot');
    const form = document.getElementById('jobify-chat-form');
    const input = document.getElementById('jobify-chat-input');
    const sendBtn = document.getElementById('jobify-chat-send');

    let statusLoaded = false;
    let isBusy = false;
    let storageKey = 'jobify_ai_history_default';
    let history = [];

    function getCookie(name) {
        const cookies = document.cookie ? document.cookie.split(';') : [];
        for (let i = 0; i < cookies.length; i += 1) {
            const cookie = cookies[i].trim();
            if (cookie.startsWith(name + '=')) {
                return decodeURIComponent(cookie.substring(name.length + 1));
            }
        }
        return '';
    }

    function getCsrfToken() {
        const inputEl = root.querySelector('input[name="csrfmiddlewaretoken"]');
        if (inputEl && inputEl.value) {
            return inputEl.value;
        }
        return getCookie('csrftoken');
    }

    function loadHistory() {
        try {
            const raw = sessionStorage.getItem(storageKey);
            const parsed = raw ? JSON.parse(raw) : [];
            return Array.isArray(parsed) ? parsed : [];
        } catch (err) {
            return [];
        }
    }

    function saveHistory() {
        try {
            sessionStorage.setItem(storageKey, JSON.stringify(history.slice(-24)));
        } catch (err) {
            // Ignore storage quota issues
        }
    }

    function clearStoredHistoryOnSignout() {
        document.querySelectorAll('a[href*="signout"]').forEach(function (link) {
            link.addEventListener('click', function () {
                try {
                    Object.keys(sessionStorage).forEach(function (key) {
                        if (key.startsWith('jobify_ai_history_')) {
                            sessionStorage.removeItem(key);
                        }
                    });
                } catch (err) {
                    // Ignore
                }
            });
        });
    }

    function scrollToBottom() {
        messagesEl.scrollTop = messagesEl.scrollHeight;
    }

    function setBanner(text, isError) {
        if (!text) {
            bannerEl.hidden = true;
            bannerEl.textContent = '';
            bannerEl.classList.remove('error');
            return;
        }
        bannerEl.textContent = text;
        bannerEl.classList.toggle('error', Boolean(isError));
        bannerEl.hidden = false;
    }

    function setStatusIndicator(label, state) {
        statusTextEl.textContent = label;
        statusDotEl.classList.remove('offline', 'loading');
        if (state === 'offline' || state === 'loading') {
            statusDotEl.classList.add(state);
        }
    }

    function appendFormattedText(container, text) {
        // Safe text rendering with lightweight **bold** support (no innerHTML injection)
        const lines = String(text || '').split('\n');
        lines.forEach(function (line, lineIndex) {
            if (lineIndex > 0) {
                container.appendChild(document.createElement('br'));
            }
            const parts = line.split(/(\*\*[^*]+\*\*)/g);
            parts.forEach(function (part) {
                if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
                    const strong = document.createElement('strong');
                    strong.textContent = part.slice(2, -2);
                    container.appendChild(strong);
                } else {
                    container.appendChild(document.createTextNode(part));
                }
            });
        });
    }

    function addMessageElement(role, text, options) {
        const opts = options || {};
        const el = document.createElement('div');
        el.className = 'jobify-chat-msg';
        if (role === 'user') {
            el.classList.add('jobify-chat-msg-user');
        } else if (role === 'error') {
            el.classList.add('jobify-chat-msg-error');
        } else {
            el.classList.add('jobify-chat-msg-assistant');
        }

        appendFormattedText(el, text);

        if (Array.isArray(opts.sources) && opts.sources.length > 0) {
            const meta = document.createElement('div');
            meta.className = 'jobify-chat-msg-meta';
            meta.textContent = 'Retrieved from Jobify DB:';

            const pillRow = document.createElement('div');
            pillRow.className = 'jobify-chat-sources';
            opts.sources.slice(0, 4).forEach(function (src) {
                const pill = document.createElement('span');
                pill.className = 'jobify-chat-source-pill';
                pill.textContent = src.job_title + ' — ' + src.company_name;
                pillRow.appendChild(pill);
            });
            meta.appendChild(pillRow);
            el.appendChild(meta);
        }

        if (opts.warning) {
            const warnEl = document.createElement('div');
            warnEl.className = 'jobify-chat-msg-meta';
            warnEl.textContent = opts.warning;
            el.appendChild(warnEl);
        }

        messagesEl.appendChild(el);
        scrollToBottom();
        return el;
    }

    function addLoadingElement() {
        const el = document.createElement('div');
        el.className = 'jobify-chat-msg jobify-chat-msg-assistant';
        const dots = document.createElement('span');
        dots.className = 'jobify-chat-typing';
        dots.setAttribute('aria-label', 'Generating answer');
        dots.innerHTML = '<span></span><span></span><span></span>';
        el.appendChild(dots);
        messagesEl.appendChild(el);
        scrollToBottom();
        return el;
    }

    function renderSuggestions(suggestions) {
        suggestionsEl.innerHTML = '';
        if (!Array.isArray(suggestions) || suggestions.length === 0) {
            suggestionsEl.hidden = true;
            return;
        }
        suggestions.forEach(function (promptText) {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'jobify-chat-chip';
            btn.textContent = promptText;
            btn.addEventListener('click', function () {
                if (isBusy) {
                    return;
                }
                input.value = promptText;
                sendMessage(promptText);
            });
            suggestionsEl.appendChild(btn);
        });
        suggestionsEl.hidden = false;
    }

    function renderConversation(welcomeMessage) {
        messagesEl.innerHTML = '';
        if (welcomeMessage) {
            addMessageElement('assistant', welcomeMessage);
        }
        history.forEach(function (item) {
            addMessageElement(item.role, item.content, { sources: item.sources });
        });
    }

    async function fetchStatus() {
        setStatusIndicator('Connecting...', 'loading');
        try {
            const resp = await fetch(statusUrl, {
                method: 'GET',
                credentials: 'same-origin',
                headers: { Accept: 'application/json' },
            });
            const data = await resp.json().catch(function () { return {}; });

            if (resp.status === 401) {
                setStatusIndicator('Sign in required', 'offline');
                setBanner(data.error || 'Please sign in to use Jobify AI Assistant.', true);
                renderSuggestions([]);
                return;
            }
            if (!resp.ok) {
                setStatusIndicator('Unavailable', 'offline');
                setBanner(data.error || 'Chatbot status is currently unavailable.', true);
                return;
            }

            storageKey = 'jobify_ai_history_' + data.role + '_' + data.username;
            history = loadHistory();
            statusLoaded = true;

            const roleLabel = data.role === 'admin' ? 'Admin Mode' : 'Job Seeker Mode';
            const ollamaReady = data.ollama && data.ollama.running && data.ollama.model_available;
            if (ollamaReady) {
                setStatusIndicator(roleLabel + ' · ' + data.model, 'online');
                if (data.vector_db && !data.vector_db.ready) {
                    setBanner('Vector DB note: ' + data.vector_db.error, false);
                } else {
                    setBanner('', false);
                }
            } else {
                setStatusIndicator(roleLabel + ' · SLM offline', 'offline');
                setBanner((data.ollama && data.ollama.error) || 'Local Ollama service is offline.', false);
            }

            renderConversation(data.welcome_message);
            renderSuggestions(data.suggestions);
        } catch (err) {
            setStatusIndicator('Offline', 'offline');
            setBanner('Could not reach the Jobify server. Please check that Django is running.', true);
        }
    }

    async function sendMessage(rawText) {
        const text = String(rawText || '').trim();
        if (!text) {
            setBanner('Please type a question before sending.', false);
            input.focus();
            return;
        }
        if (isBusy) {
            return;
        }

        setBanner('', false);
        isBusy = true;
        sendBtn.disabled = true;
        input.value = '';

        const priorHistory = history.slice(-12).map(function (entry) {
            return { role: entry.role, content: entry.content };
        });

        addMessageElement('user', text);
        const loadingEl = addLoadingElement();

        try {
            const resp = await fetch(messageUrl, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': 'application/json',
                    Accept: 'application/json',
                    'X-CSRFToken': getCsrfToken(),
                },
                body: JSON.stringify({
                    message: text,
                    history: priorHistory,
                }),
            });

            const data = await resp.json().catch(function () { return {}; });
            loadingEl.remove();

            if (!resp.ok) {
                const errMsg = data.error || 'Unable to generate a response right now. Please try again.';
                addMessageElement('error', errMsg);
                if (data.error_code === 'ollama_unavailable' || data.error_code === 'ollama_model_missing') {
                    setStatusIndicator('SLM offline', 'offline');
                }
                return;
            }

            const answer = data.answer || 'No response received.';
            addMessageElement('assistant', answer, {
                sources: data.sources,
                warning: data.warning,
            });

            history.push({ role: 'user', content: text });
            history.push({ role: 'assistant', content: answer, sources: data.sources || [] });
            saveHistory();
        } catch (err) {
            loadingEl.remove();
            addMessageElement(
                'error',
                'Network error while contacting Jobify AI Assistant. Please verify the server is running.'
            );
        } finally {
            isBusy = false;
            sendBtn.disabled = false;
            input.focus();
        }
    }

    function openPanel() {
        panel.hidden = false;
        fab.setAttribute('aria-expanded', 'true');
        if (!statusLoaded) {
            fetchStatus();
        }
        setTimeout(function () {
            input.focus();
            scrollToBottom();
        }, 50);
    }

    function closePanel() {
        panel.hidden = true;
        fab.setAttribute('aria-expanded', 'false');
    }

    fab.addEventListener('click', function () {
        if (panel.hidden) {
            openPanel();
        } else {
            closePanel();
        }
    });

    closeBtn.addEventListener('click', closePanel);

    clearBtn.addEventListener('click', function () {
        history = [];
        saveHistory();
        statusLoaded = false;
        fetchStatus();
    });

    form.addEventListener('submit', function (event) {
        event.preventDefault();
        sendMessage(input.value);
    });

    document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && !panel.hidden) {
            closePanel();
        }
    });

    clearStoredHistoryOnSignout();
})();
