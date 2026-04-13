/**
 * Driveway Watcher - Authentication Module
 * Handles login, token storage, and authenticated requests
 */

// Get/set auth token from localStorage
function getAuthToken() {
    return localStorage.getItem('authToken');
}

function setAuthToken(token) {
    localStorage.setItem('authToken', token);
}

function clearAuthToken() {
    localStorage.removeItem('authToken');
}

function isAuthenticated() {
    return getAuthToken() !== null;
}

/**
 * Show/hide login screen
 */
function showLoginScreen() {
    document.getElementById('login-screen').classList.add('active');
    document.getElementById('app-container').classList.remove('active');
    document.getElementById('password-input').focus();
}

function hideLoginScreen() {
    document.getElementById('login-screen').classList.remove('active');
    document.getElementById('app-container').classList.add('active');
}

/**
 * Attempt login with password
 */
async function login() {
    const password = document.getElementById('password-input').value;
    const loginBtn = document.getElementById('login-btn');
    const errorMsg = document.getElementById('login-error');

    if (!password) {
        errorMsg.textContent = 'Please enter a password';
        errorMsg.style.display = 'block';
        return;
    }

    // Disable button and show loading
    loginBtn.disabled = true;
    loginBtn.innerHTML = '<span class="loading-spinner"></span> Logging in...';
    errorMsg.style.display = 'none';

    try {
        const response = await fetch(CONFIG.API_URL + '/api/login', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ password })
        });

        if (response.ok) {
            const data = await response.json();
            setAuthToken(data.token);
            hideLoginScreen();
            console.log('[Auth] Login successful');

            // Initialize app now that we're authenticated
            initializeApp();
        } else {
            const error = await response.json();
            errorMsg.textContent = error.detail || 'Invalid password';
            errorMsg.style.display = 'block';
            loginBtn.disabled = false;
            loginBtn.textContent = 'Login';
        }
    } catch (error) {
        console.error('[Auth] Login error:', error);
        errorMsg.textContent = 'Connection error - please try again';
        errorMsg.style.display = 'block';
        loginBtn.disabled = false;
        loginBtn.textContent = 'Login';
    }
}

/**
 * Logout and clear token
 */
function logout() {
    clearAuthToken();
    showLoginScreen();
    console.log('[Auth] Logged out');
}

/**
 * Make authenticated fetch request
 */
async function authenticatedFetch(url, options = {}) {
    const token = getAuthToken();

    if (!token) {
        console.warn('[Auth] No token available, redirecting to login');
        showLoginScreen();
        throw new Error('Not authenticated');
    }

    // Add auth header
    options.headers = {
        ...options.headers,
        'Authorization': `Bearer ${token}`
    };

    const response = await fetch(url, options);

    // If unauthorized, clear token and show login
    if (response.status === 401) {
        console.warn('[Auth] Token invalid or expired, logging out');
        clearAuthToken();
        showLoginScreen();
        throw new Error('Authentication expired');
    }

    return response;
}

/**
 * Check auth status on page load
 */
function checkAuth() {
    if (isAuthenticated()) {
        console.log('[Auth] Token found, user authenticated');
        hideLoginScreen();
        initializeApp();
    } else {
        console.log('[Auth] No token found, showing login');
        showLoginScreen();
    }
}

/**
 * Initialize app after authentication
 */
function initializeApp() {
    // Initialize approvals client if not already done
    if (typeof approvalsClient !== 'undefined' && !approvalsClient.isInitialized) {
        approvalsClient.init();
        approvalsClient.isInitialized = true;
    }

    // Initialize live view if not already done
    if (typeof liveView !== 'undefined' && !liveView.isInitialized) {
        liveView.init();
        liveView.isInitialized = true;
    }

    // Initialize history if available
    if (typeof initHistory !== 'undefined') {
        initHistory();
    }
}

// Handle enter key in password field
document.addEventListener('DOMContentLoaded', () => {
    const passwordInput = document.getElementById('password-input');
    if (passwordInput) {
        passwordInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                login();
            }
        });
    }

    // Check auth status on load
    checkAuth();
});

// Export functions
window.login = login;
window.logout = logout;
window.authenticatedFetch = authenticatedFetch;
window.isAuthenticated = isAuthenticated;
window.getAuthToken = getAuthToken;

console.log('[Auth] Module loaded');
