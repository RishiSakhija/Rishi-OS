// Rishi-OS Control Room - Vanilla JS
document.addEventListener('DOMContentLoaded', () => {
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

    // Attach auth token to all API calls
    function attachAuthToken() {
        const headers = new Headers();
        if (token) {
            headers.append('X-Auth-Token', token);
        }
        // Fetch all API calls need to include the header
        // This is a simplified approach - in production use an axios interceptor or similar
    }

    // Login/out handling
    const loginBtn = document.querySelector('.login-btn');
    const signupBtn = document.querySelector('.signup-btn');

    // Tab switching
    tabs.forEach(tab => {
        tab.addEventListener('click', () => {
            tabs.forEach(t => t.classList.remove('active'));
            tab.classList.add('active');
            const tabId = tab.getAttribute('data-tab');
            panels.forEach(panel => {
                panel.classList.add('hidden');
                if (panel.id === tabId) panel.classList.remove('hidden');
            });
        });
    });

    // Initial tab show
    document.querySelector('.tab[data-tab="command-center"]').click();

    // Toast function
    function showToast(message, isError = false) {
        toast.textContent = message;
        toast.style.display = 'block';
        if (isError) toast.style.background = '#ff5252';
        setTimeout(() => {
            toast.style.display = 'none';
        }, 3000);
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
    // ( simplified - would normally have a login form )
    async function tryLogin() {
        const response = await apiFetch('/api/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ password: 'rishios25' })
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

    // Render sidebar
    function renderSidebar() {
        // Fetch status
        const statusResp = await apiFetch('/api/auth/status');
        const statusData = await statusResp.json();
        authenticated = statusData.authenticated;

        const statusClass = authenticated ? 'green' : 'red';
        const statusText = authenticated ? 'Supabase Connected' : 'Supabase Disconnected';
        const statusHTML = `
            <span class="status ${statusClass}">${statusText}</span>
        `;
        // Insert into sidebar
        const statusDiv = document.createElement('div');
        statusDiv.innerHTML = statusHTML;
        // Find a good place to insert - after the title
        const title = sidebar.querySelector('h1');
        if (title) {
            title.parentNode.insertBefore(statusDiv, title.nextSibling);
        }

        // Fetch and display brands
        const brandsResp = await apiFetch('/api/bootstrap');
        const brandsData = await brandsResp.json();
        const brandsList = document.createElement('div');
        brandsList.innerHTML = '<strong>L Providers:</strong> ' + (brandsData.providers || []).join(', ');
        // Just show count for now
        showToast(`Loaded ${brandsData.brands ? brandsData.brands.length : 0} brands`);
    }

    // Initial render
    renderSidebar();

    // Sign in button click
    if (loginBtn) {
        loginBtn.addEventListener('click', tryLogin);
    }
});