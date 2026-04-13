/**
 * Driveway Watcher - Main App Logic
 * Handles tab switching, toast notifications, and app initialization
 */

/**
 * Switch to a specific tab
 * @param {string} tabId - ID of the tab pane to switch to
 */
function switchTab(tabId) {
    const tabButtons = document.querySelectorAll('.tab-button');
    const tabPanes = document.querySelectorAll('.tab-pane');

    // Remove active class from all buttons and panes
    tabButtons.forEach(btn => btn.classList.remove('active'));
    tabPanes.forEach(pane => pane.classList.remove('active'));

    // Find and activate the target tab
    const targetPane = document.getElementById(tabId);
    if (targetPane) {
        targetPane.classList.add('active');

        // Find and activate the corresponding button
        tabButtons.forEach(btn => {
            if (btn.getAttribute('data-tab') === tabId) {
                btn.classList.add('active');
            }
        });

        // Haptic feedback
        if ('vibrate' in navigator) {
            navigator.vibrate(10);
        }
    }
}

// Tab switching - attach click handlers
document.addEventListener('DOMContentLoaded', () => {
    const tabButtons = document.querySelectorAll('.tab-button');

    tabButtons.forEach(button => {
        button.addEventListener('click', () => {
            const targetTab = button.getAttribute('data-tab');
            switchTab(targetTab);
        });
    });
});

/**
 * Show toast notification
 * @param {string} message - Message to display
 * @param {string} type - Type: 'success', 'error', 'info'
 * @param {number} duration - Duration in ms (default: 3000)
 */
function showToast(message, type = 'info', duration = 3000) {
    const container = document.getElementById('toast-container');

    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.textContent = message;

    container.appendChild(toast);

    // Auto-remove after duration
    setTimeout(() => {
        toast.style.animation = 'slideUp 0.3s ease-out';
        setTimeout(() => {
            container.removeChild(toast);
        }, 300);
    }, duration);

    // Haptic feedback for errors
    if (type === 'error' && 'vibrate' in navigator) {
        navigator.vibrate([100, 50, 100]);
    }
}

/**
 * Update connection status indicator
 * @param {boolean} connected - Connection state
 * @param {string} text - Status text
 */
function updateConnectionStatus(connected, text) {
    const statusEl = document.getElementById('connection-status');
    const textEl = document.getElementById('connection-text');

    if (connected) {
        statusEl.classList.add('connected');
    } else {
        statusEl.classList.remove('connected');
    }

    textEl.textContent = text;
}

/**
 * Update pending count badge
 * @param {number} count - Number of pending approvals
 */
function updatePendingCount(count) {
    const pendingCountEl = document.getElementById('pending-count');
    const badgeEl = document.getElementById('approval-badge');

    pendingCountEl.textContent = count;
    badgeEl.textContent = count > 0 ? count : '';

    // Show/hide empty state
    const emptyState = document.getElementById('empty-state');
    if (count === 0) {
        emptyState.classList.add('show');
    } else {
        emptyState.classList.remove('show');
    }
}

/**
 * Format timestamp to relative time
 * @param {string} isoString - ISO timestamp
 * @returns {string} - Formatted time (e.g., "2 minutes ago")
 */
function formatTimestamp(isoString) {
    const date = new Date(isoString);
    const now = new Date();
    const diffMs = now - date;
    const diffSec = Math.floor(diffMs / 1000);
    const diffMin = Math.floor(diffSec / 60);
    const diffHour = Math.floor(diffMin / 60);

    if (diffSec < 60) {
        return 'Just now';
    } else if (diffMin < 60) {
        return `${diffMin} minute${diffMin > 1 ? 's' : ''} ago`;
    } else if (diffHour < 24) {
        return `${diffHour} hour${diffHour > 1 ? 's' : ''} ago`;
    } else {
        return date.toLocaleDateString() + ' ' + date.toLocaleTimeString();
    }
}

// Add slide up animation
const style = document.createElement('style');
style.textContent = `
    @keyframes slideUp {
        from {
            transform: translateY(0);
            opacity: 1;
        }
        to {
            transform: translateY(-100%);
            opacity: 0;
        }
    }
`;
document.head.appendChild(style);

/**
 * Get notification preference from localStorage
 * @returns {boolean} - True if notifications are enabled at app level
 */
function getNotificationPreference() {
    const pref = localStorage.getItem('notificationsEnabled');
    // Default to true if not set
    return pref === null ? true : pref === 'true';
}

/**
 * Set notification preference in localStorage
 * @param {boolean} enabled - Whether to enable notifications at app level
 */
function setNotificationPreference(enabled) {
    localStorage.setItem('notificationsEnabled', enabled.toString());
    console.log('[App] Notification preference set to:', enabled);
}

/**
 * Check if notifications are fully enabled (browser + app)
 * @returns {boolean}
 */
function areNotificationsEnabled() {
    return Notification.permission === 'granted' && getNotificationPreference();
}

/**
 * Update notification button appearance
 */
function updateNotificationButton() {
    const notifBtn = document.getElementById('notification-btn');
    if (!notifBtn) return;

    const permission = Notification.permission;
    const appEnabled = getNotificationPreference();

    if (permission === 'granted' && appEnabled) {
        notifBtn.textContent = '🔔';
        notifBtn.title = 'Notifications enabled (click to disable)';
        notifBtn.style.opacity = '1';
    } else if (permission === 'granted' && !appEnabled) {
        notifBtn.textContent = '🔕';
        notifBtn.title = 'Notifications disabled (click to enable)';
        notifBtn.style.opacity = '0.6';
    } else if (permission === 'denied') {
        notifBtn.textContent = '🔔';
        notifBtn.title = 'Notifications blocked - enable in browser settings';
        notifBtn.style.opacity = '0.3';
    } else {
        notifBtn.textContent = '🔔';
        notifBtn.title = 'Click to enable notifications';
        notifBtn.style.opacity = '1';
    }
}

/**
 * Check if running on iOS
 */
function isIOS() {
    return /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream;
}

/**
 * Check if running as standalone PWA (installed to home screen)
 */
function isStandalone() {
    return (window.navigator.standalone) || window.matchMedia('(display-mode: standalone)').matches;
}

/**
 * Toggle notification permission (request or toggle app-level enable/disable)
 */
async function requestNotificationPermission() {
    if (!('Notification' in window)) {
        // Check if iOS but not installed
        if (isIOS() && !isStandalone()) {
            showToast('📱 Install app to home screen to enable notifications', 'info', 6000);

            // Show detailed instructions
            setTimeout(() => {
                showToast('Tap Share → Add to Home Screen', 'info', 8000);
            }, 2000);
        } else {
            showToast('Notifications not supported on this device', 'error');
        }
        return false;
    }

    const permission = Notification.permission;
    console.log('[App] Current notification permission:', permission);

    // If permission already granted, toggle app-level preference
    if (permission === 'granted') {
        const currentPref = getNotificationPreference();
        const newPref = !currentPref;

        setNotificationPreference(newPref);
        updateNotificationButton();

        if (newPref) {
            showToast('🔔 Notifications enabled', 'success');

            // Show test notification
            try {
                new Notification('Driveway Watcher', {
                    body: 'Notifications are now enabled',
                    icon: '/icons/icon-192.png',
                    badge: '/icons/icon-192.png',
                    vibrate: [200, 100, 200]
                });
            } catch (e) {
                console.error('[App] Error showing test notification:', e);
            }
        } else {
            showToast('🔕 Notifications disabled', 'info');
        }

        return newPref;
    }

    // If permission denied, show help message
    if (permission === 'denied') {
        showToast('Notifications blocked - enable in browser settings', 'error', 5000);
        return false;
    }

    // Request permission for first time
    showToast('Please allow notifications in the popup', 'info', 3000);

    try {
        console.log('[App] Requesting notification permission...');
        const result = await Notification.requestPermission();
        console.log('[App] Notification permission result:', result);

        if (result === 'granted') {
            setNotificationPreference(true);
            updateNotificationButton();
            showToast('🔔 Notifications enabled!', 'success', 3000);

            // Show test notification
            setTimeout(() => {
                new Notification('Driveway Watcher - Enabled', {
                    body: 'You will now receive alerts when vehicles park in your driveway',
                    icon: '/icons/icon-192.png',
                    badge: '/icons/icon-192.png',
                    vibrate: [200, 100, 200],
                    requireInteraction: false
                });
            }, 500);

            return true;
        } else if (result === 'denied') {
            updateNotificationButton();
            showToast('Notifications blocked - you can enable them in browser settings', 'error', 5000);
            return false;
        } else {
            showToast('Notifications not enabled', 'info');
            return false;
        }
    } catch (error) {
        console.error('[App] Error requesting notification permission:', error);
        showToast('Error enabling notifications: ' + error.message, 'error', 5000);
        return false;
    }
}

// Export functions for use in other scripts
window.switchTab = switchTab;
window.showToast = showToast;
window.updateConnectionStatus = updateConnectionStatus;
window.updatePendingCount = updatePendingCount;
window.formatTimestamp = formatTimestamp;
window.requestNotificationPermission = requestNotificationPermission;
window.areNotificationsEnabled = areNotificationsEnabled;
window.updateNotificationButton = updateNotificationButton;

/**
 * Show iOS install prompt banner
 */
function showIOSInstallPrompt() {
    if (!isIOS() || isStandalone()) return;

    // Check if user has dismissed this before
    if (localStorage.getItem('iosInstallPromptDismissed')) return;

    // Show after 3 seconds
    setTimeout(() => {
        const banner = document.createElement('div');
        banner.style.cssText = `
            position: fixed;
            top: 60px;
            left: 10px;
            right: 10px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 15px;
            border-radius: 12px;
            box-shadow: 0 10px 25px rgba(0,0,0,0.3);
            z-index: 10000;
            font-size: 14px;
            line-height: 1.5;
        `;

        banner.innerHTML = `
            <div style="display: flex; justify-content: space-between; align-items: flex-start;">
                <div style="flex: 1;">
                    <div style="font-weight: bold; margin-bottom: 5px;">📱 Install Driveway Watcher</div>
                    <div style="font-size: 13px; opacity: 0.95;">
                        Tap <strong>Share</strong> <svg style="width: 14px; height: 14px; display: inline; vertical-align: middle;" viewBox="0 0 24 24" fill="white"><path d="M18 16v2H6v-2H4v2c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2v-2h-2zM7 9l1.4 1.4L11 7.8V16h2V7.8l2.6 2.6L17 9l-5-5-5 5z"/></svg> then <strong>Add to Home Screen</strong> for notifications
                    </div>
                </div>
                <button onclick="this.parentElement.parentElement.remove(); localStorage.setItem('iosInstallPromptDismissed', 'true');"
                        style="background: none; border: none; color: white; font-size: 24px; cursor: pointer; padding: 0 0 0 10px;">×</button>
            </div>
        `;

        document.body.appendChild(banner);

        // Auto-dismiss after 15 seconds
        setTimeout(() => {
            banner.style.transition = 'opacity 0.5s';
            banner.style.opacity = '0';
            setTimeout(() => banner.remove(), 500);
        }, 15000);
    }, 3000);
}

// Initialize notification button on page load
document.addEventListener('DOMContentLoaded', () => {
    updateNotificationButton();
    showIOSInstallPrompt();
});

console.log('[App] Initialized');
