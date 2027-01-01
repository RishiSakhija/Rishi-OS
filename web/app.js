// Rishi-OS Control Room - Vanilla JS
document.addEventListener('DOMContentLoaded', () => {
    // ---- Global error handlers (crash-proof the UI) ----
    window.addEventListener('error', (e) => {
        showError('JavaScript Error: ' + (e.message || 'Unknown error'));
    });
    window.addEventListener('unhandledrejection', (e) => {
        showError('Unhandled Promise Rejection: ' + (e.reason || 'Unknown error'));
    });

    const apiBase = '/api';
    let authenticated = false;
    let token = '';

    // Helper to escape HTML so user/DB text never breaks layout
    function esc(str) {
        return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    // Check auth from localStorage
    const savedToken = localStorage.getItem('rishi_os_token');
    if (savedToken) {
        token = savedToken;
        authenticated = true;
        attachAuthToken();
    }

    // DOM elements
    const sidebar = document.querySelector('.sidebar');
    const mainContent = document.querySelector('.main-content');
    const toast = document.getElementById('toast');
    const errorBanner = document.getElementById('js-error-banner');
    const errorMessage = document.getElementById('error-message');
    const dismissError = document.querySelector('.dismiss-error');

    function showError(msg) {
        if (errorMessage) errorMessage.textContent = esc(msg);
        if (errorBanner) errorBanner.classList.remove('hidden');
    }
    function hideError() {
        if (errorBanner) errorBanner.classList.add('hidden');
    }
    function hideErrorLater() {
        hideError();
        setTimeout(hideError, 5000);
    }

    // Attach auth token to every API call
    function attachAuthToken() {
        const headers = new Headers();
        if (token) headers.append('X-Auth-Token', token);
    }

    // ---- DOM elements ----
    const loginBtn = document.getElementById('signin-btn');
    const passwordInput = document.getElementById('password-input');
    const tabs = document.querySelectorAll('.tab');
    const panels = document.querySelectorAll('.panel');
    const loginScreen = document.getElementById('login-screen');
    const appShell = document.getElementById('app-shell');
    const loadingScreen = document.getElementById('loading-screen');
    const refreshBtn = document.getElementById('refresh-btn');
    const logoutBtn = document.getElementById('logout-btn');

    // ---- Authentication flow ----
    function tryLogin() {
        const pw = passwordInput ? passwordInput.value : '';
        apiFetch('/api/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ password: pw })
        })
        .then(r => r.json())
        .then(data => {
            if (r.response.ok) {
                token = data.token;
                localStorage.setItem('rishi_os_token', token);
                authenticated = true;
                attachAuthToken();
                showToast('Logged in successfully');
                showView('app');
                renderSidebar();
            } else {
                showToast('Login failed', true);
            }
        })
        .catch(() => showToast('Login failed', true));
    }

    // View management
    function showView(view) {
        // Hide all screens
        loginScreen.classList.add('hidden');
        appShell.classList.add('hidden');
        loadingScreen.classList.add('hidden');
        if (view === 'login') {
            loginScreen.classList.remove('hidden');
        } else if (view === 'app') {
            appShell.classList.remove('hidden');
        } else if (view === 'loading') {
            loadingScreen.classList.remove('hidden');
        }
    }

    // ---- API helper ----
    function apiFetch(path, options = {}) {
        const headers = new Headers();
        if (token) headers.append('X-Auth-Token', token);
        if (!options.headers) options.headers = headers;
        else options.headers = { ...options.headers, ...headers };
        return fetch(apiBase + path, { ...options, headers: options.headers });
    }

    // ---- Sidebar rendering ----
    function renderSidebar() {
        // Auth status
        return apiFetch('/api/auth/status')
        .then(r => r.json())
        .then(data => {
            authenticated = data.authenticated;
            const statusClass = authenticated ? 'online' : 'offline';
            const statusText = authenticated ? 'Supabase Connected' : 'Supabase Disconnected';
            const statusHTML = '<span class="status ' + statusClass + '">' + statusText + '</span>';
            const statusDiv = document.querySelector('.status-indicator');
            if (statusDiv) statusDiv.innerHTML = statusHTML;

            // Providers
            const provDiv = document.getElementById('providers-info');
            if (provDiv) {
                const boot = await apiFetch('/api/bootstrap');
                const b = await boot.json();
                provDiv.innerHTML = 'Providers: ' + (b.providers ? b.providers.join(', ') : 'none');
            }
            const agentsDiv = document.getElementById('agents-count-info');
            if (agentsDiv) {
                agentsDiv.textContent = 'Agents: ' + (b.agents ? b.agents.length : 0);
            }
        });
    }

    // ---- Initialisation ----
    function init() {
        // Show loading screen first
        showView('loading');

        // Check auth status
        apiFetch('/api/auth/status')
        .then(r => r.json())
        .then(data => {
            authenticated = data.authenticated;
            if (authenticated) {
                showView('app');
                renderSidebar();
            } else {
                showView('login');
            }
        })
        .catch(() => {
            showView('login');
        });
    }

    // ---- Event listeners ----
    if (loginBtn) {
        loginBtn.addEventListener('click', tryLogin);
    }
    if (passwordInput) {
        passwordInput.addEventListener('keypress', e => {
            if (e.key === 'Enter') tryLogin();
        });
    }
    if (refreshBtn) {
        refreshBtn.addEventListener('click', () => renderSidebar());
    }
    if (logoutBtn) {
        logoutBtn.addEventListener('click', () => {
            token = '';
            localStorage.removeItem('rishi_os_token');
            authenticated = false;
            attachAuthToken();
            showView('login');
        });
    }

    // ---- Tab switching ----
    tabs.forEach(tab => {
        tab.addEventListener('click', () => {
            tabs.forEach(t => t.classList.remove('active'));
            tab.classList.add('active');
            panels.forEach(p => panel.classList.add('hidden'));
            document.getElementById(tab.dataset.tab).classList.remove('hidden');
        });
    });

    // ---- Toast ----
    function showToast(msg, isError = false) {
        if (toast) {
            toast.textContent = msg;
            toast.style.display = 'block';
            if (isError) toast.style.background = '#ff5252';
            setTimeout(() => toast.style.display = 'none', 3000);
        }
    }

    // ---- Fetch with auth ----
    function apiFetch(path, options = {}) {
        const headers = new Headers();
        if (token) headers.append('X-Auth-Token', token);
        if (!options.headers) options.headers = headers;
        else options.headers = { ...options.headers, ...headers };
        return fetch(apiBase + path, { ...options, headers: options.headers });
    }

    // ---- Initialise ----
    init();
})();