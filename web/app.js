// Rishi-OS Control Room - Vanilla JS
document.addEventListener('DOMContentLoaded', () => {
    // ---- Global error handlers (crash-proof the UI) ----
    window.addEventListener('error', (e) => {
        showError(`JavaScript Error: ${e.message}`);
    });
    window.addEventListener('unhandledrejection', (e) => {
        showError(`Unhandled Promise Rejection: ${e.reason}`);
    });

    const apiBase = '/api';
    let authenticated = false;
    let token = '';

    // Check auth from localStorage
    const savedToken = localStorage.getItem('rishi-os-token');
    if (savedToken) {
        token = savedToken;
        authenticated = true;
        attachAuthToken();
    }

    // Element references
    const sidebar = document.querySelector('.sidebar');
    const main = document.querySelector('.main');
    const tabs = document.querySelectorAll('.tab');
    const panels = document.querySelectorAll('.panel');
    const toast = document.querySelector('.toast');
    const errorBanner = document.getElementById('js-error-banner');
    const errorMessage = document.getElementById('error-message');
    const dismissError = document.querySelector('.dismiss-error');

    // Show error in UI
    function showError(message) {
        if (errorMessage) errorMessage.textContent = message;
        if (errorBanner) errorBanner.classList.remove('hidden');
    }

    function hideError() {
        if (errorBanner) errorBanner.classList.add('hidden');
    }

    function hideErrorLater() {
        hideError();
        setTimeout(hideError, 5000);
    }

    // Attach auth token to all API calls
    function attachAuthToken() {
        const headers = new Headers();
        if (token) {
            headers.append('X-Auth-Token', token);
        }
    }

    // Login/out handling
    const loginBtn = document.getElementById('signin-btn');
    const passwordInput = document.getElementById('password-input');

    // Tab switching
    tabs.forEach(tab => {
        tab.addEventListener('click', () => {
            tabs.forEach(t => t.classList.remove('active'));
            tab.classList.add('active');
            panels.forEach(panel => {
                panel.classList.add('hidden');
                if (panel.id === tabId) panel.classList.remove('hidden');
            });
        });
    });

    // Initial tab show - command center by default
    if (tabs.length > 0) {
        tabs[0].classList.add('active');
        if (panels.length > 0) panels[0].classList.remove('hidden');
    }

    // Toast function
    function showToast(message, isError = false) {
        if (toast) {
            toast.textContent = message;
            toast.style.display = 'block';
            if (isError) toast.style.background = '#ff5252';
            setTimeout(() => {
                toast.style.display = 'none';
            }, 3000);
        }
    }

    function hideToast() {
        if (toast) toast.style.display = 'none';
    }

    // Fetch with auth
    async function apiFetch(path, options = {}) {
        const headers = new Headers();
        if (token) {
            headers.append('X-Auth-Token', token);
        }
        if (!options.headers) {
            options.headers = headers;
        } else {
            options.headers = { ...options.headers, ...headers };
        }
        const response = await fetch(`${apiBase}${path}`, {
            ...options,
            headers: options.headers
        });
        return response;
    }

    // Sign in handler
    async function tryLogin() {
        const password = passwordInput ? passwordInput.value : '';
        const response = await apiFetch('/api/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ password: password })
        });
        const data = await response.json();
        if (response.ok) {
            token = data.token;
            localStorage.setItem('rishi-os-token', token);
            authenticated = true;
            attachAuthToken();
            showToast('Logged in successfully');
            renderSidebar();
        } else {
            showToast('Login failed', true);
        }
    }

    // Render sidebar with auth state
    function renderSidebar() {
        // Fetch status
        const statusResp = await apiFetch('/api/auth/status');
        const statusData = await statusResp.json();
        authenticated = statusData.authenticated;

        // Update sidebar status indicator
        const statusIndicator = document.querySelector('.status');
        if (statusIndicator) {
            const statusClass = authenticated ? 'online' : 'offline';
            const statusText = authenticated ? 'Supabase Connected' : 'Supabase Disconnected';
            statusIndicator.className = `status ${statusClass}`;
            statusIndicator.textContent = statusText;
        }

        // Fetch and display brands
        const brandsResp = await apiFetch('/api/bootstrap');
        const brandsData = await brandsResp.json();
        showToast(`Loaded ${brandsData.brands ? brandsData.brands.length : 0} brands`);
    }

    // Initial render - show appropriate screen based on auth state
    function init() {
        renderSidebar();
    }

    // Start the app
    init();

    // Sign in button click
    if (loginBtn) {
        loginBtn.addEventListener('click', tryLogin);
    }

    // Dismiss error button
    if (dismissError) {
        dismissError.addEventListener('click', hideError);
    }
}());