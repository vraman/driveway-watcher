/**
 * Driveway Watcher - PWA Registration and Features
 *
 * Handles service worker registration, install prompts, and PWA features
 */

// Service Worker Registration
if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/static/sw.js')
            .then((registration) => {
                console.log('[PWA] Service Worker registered:', registration.scope);

                // Check for updates periodically
                setInterval(() => {
                    registration.update();
                }, 60000); // Check every minute
            })
            .catch((error) => {
                console.error('[PWA] Service Worker registration failed:', error);
            });
    });
}

// Install Prompt Handler
let deferredPrompt = null;
const installBanner = document.getElementById('install-banner');
const installBtn = document.getElementById('install-btn');
const dismissBtn = document.getElementById('dismiss-btn');

// Capture the beforeinstallprompt event
window.addEventListener('beforeinstallprompt', (e) => {
    console.log('[PWA] Install prompt available');

    // Prevent the mini-infobar from appearing on mobile
    e.preventDefault();

    // Stash the event so it can be triggered later
    deferredPrompt = e;

    // Show custom install banner
    if (installBanner) {
        installBanner.classList.add('show');
    }
});

// Handle install button click
if (installBtn) {
    installBtn.addEventListener('click', async () => {
        if (!deferredPrompt) {
            console.log('[PWA] No install prompt available');
            showIOSInstallInstructions();
            return;
        }

        // Show the install prompt
        deferredPrompt.prompt();

        // Wait for the user to respond to the prompt
        const { outcome } = await deferredPrompt.userChoice;
        console.log(`[PWA] User response to install prompt: ${outcome}`);

        // Clear the deferredPrompt
        deferredPrompt = null;

        // Hide the install banner
        if (installBanner) {
            installBanner.classList.remove('show');
        }
    });
}

// Handle dismiss button click
if (dismissBtn) {
    dismissBtn.addEventListener('click', () => {
        if (installBanner) {
            installBanner.classList.remove('show');
        }

        // Remember the dismissal
        localStorage.setItem('install-banner-dismissed', Date.now());
    });
}

// Check if banner was recently dismissed
function shouldShowBanner() {
    const dismissed = localStorage.getItem('install-banner-dismissed');
    if (!dismissed) return true;

    // Show again after 7 days
    const sevenDays = 7 * 24 * 60 * 60 * 1000;
    return (Date.now() - parseInt(dismissed)) > sevenDays;
}

// Hide banner if recently dismissed
if (!shouldShowBanner() && installBanner) {
    installBanner.style.display = 'none';
}

// iOS Install Instructions
function showIOSInstallInstructions() {
    const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream;
    const isStandalone = window.navigator.standalone;

    if (isIOS && !isStandalone) {
        alert(
            'To install Driveway Watcher on your iPhone:\n\n' +
            '1. Tap the Share button (⎋) at the bottom of Safari\n' +
            '2. Scroll down and tap "Add to Home Screen"\n' +
            '3. Tap "Add" in the top right corner\n\n' +
            'The app will then appear on your home screen!'
        );
    }
}

// Detect if running in standalone mode
window.addEventListener('DOMContentLoaded', () => {
    const isStandalone = window.matchMedia('(display-mode: standalone)').matches ||
                        window.navigator.standalone === true;

    if (isStandalone) {
        console.log('[PWA] Running in standalone mode');
        document.body.classList.add('standalone-mode');

        // Hide install banner
        if (installBanner) {
            installBanner.style.display = 'none';
        }
    }
});

// Online/Offline Status
const offlineIndicator = document.getElementById('offline-indicator');

function updateOnlineStatus() {
    if (!navigator.onLine) {
        console.log('[PWA] App is offline');
        if (offlineIndicator) {
            offlineIndicator.classList.add('show');
        }
    } else {
        console.log('[PWA] App is online');
        if (offlineIndicator) {
            offlineIndicator.classList.remove('show');
        }
    }
}

window.addEventListener('online', updateOnlineStatus);
window.addEventListener('offline', updateOnlineStatus);

// Initial check
updateOnlineStatus();

// Pull-to-Refresh
let startY = 0;
let isPulling = false;
const pullThreshold = 80;
const pullIndicator = document.getElementById('pull-to-refresh');

document.addEventListener('touchstart', (e) => {
    if (window.scrollY === 0) {
        startY = e.touches[0].pageY;
        isPulling = true;
    }
}, { passive: true });

document.addEventListener('touchmove', (e) => {
    if (!isPulling) return;

    const currentY = e.touches[0].pageY;
    const distance = currentY - startY;

    if (distance > 0 && distance < pullThreshold * 2) {
        if (pullIndicator) {
            const opacity = Math.min(distance / pullThreshold, 1);
            pullIndicator.style.opacity = opacity;

            if (distance > pullThreshold) {
                pullIndicator.textContent = 'Release to refresh...';
            } else {
                pullIndicator.textContent = 'Pull to refresh...';
            }
        }
    }
}, { passive: true });

document.addEventListener('touchend', (e) => {
    if (!isPulling) return;

    const distance = (e.changedTouches[0].pageY - startY);

    if (distance > pullThreshold) {
        // Trigger refresh
        if (pullIndicator) {
            pullIndicator.textContent = 'Refreshing...';
            pullIndicator.classList.add('show');
        }

        // Reload page after brief delay
        setTimeout(() => {
            window.location.reload();
        }, 500);
    } else {
        if (pullIndicator) {
            pullIndicator.style.opacity = 0;
        }
    }

    isPulling = false;
}, { passive: true });

// Push Notifications Support
async function requestNotificationPermission() {
    if (!('Notification' in window)) {
        console.log('[PWA] Push notifications not supported');
        return false;
    }

    if (Notification.permission === 'granted') {
        console.log('[PWA] Notification permission already granted');
        return true;
    }

    if (Notification.permission !== 'denied') {
        const permission = await Notification.requestPermission();
        console.log('[PWA] Notification permission:', permission);
        return permission === 'granted';
    }

    return false;
}

// Local notification helper (for browser notifications without server push)
function showLocalNotification(title, body, icon = '/icons/icon-192.png') {
    if (Notification.permission === 'granted') {
        new Notification(title, {
            body: body,
            icon: icon,
            badge: '/icons/icon-72.png',
            vibrate: [200, 100, 200]
        });
    }
}

// Expose notification functions globally
window.requestNotificationPermission = requestNotificationPermission;
window.showLocalNotification = showLocalNotification;

// Haptic Feedback (Vibration API)
function hapticFeedback(pattern = [10]) {
    if ('vibrate' in navigator) {
        navigator.vibrate(pattern);
    }
}

// Add haptic feedback to buttons
document.querySelectorAll('button, .haptic-feedback').forEach(el => {
    el.addEventListener('click', () => {
        hapticFeedback([10]);
    });
});

// App Update Handler
let newWorker = null;

if ('serviceWorker' in navigator) {
    navigator.serviceWorker.addEventListener('controllerchange', () => {
        console.log('[PWA] New service worker activated, reloading...');
        window.location.reload();
    });

    navigator.serviceWorker.ready.then((registration) => {
        registration.addEventListener('updatefound', () => {
            newWorker = registration.installing;

            newWorker.addEventListener('statechange', () => {
                if (newWorker.state === 'installed' && navigator.serviceWorker.controller) {
                    console.log('[PWA] New version available!');

                    // Show update notification
                    if (confirm('A new version of Driveway Watcher is available. Update now?')) {
                        newWorker.postMessage({ type: 'SKIP_WAITING' });
                    }
                }
            });
        });
    });
}

// Share API Support
async function shareContent(title, text, url) {
    if (navigator.share) {
        try {
            await navigator.share({
                title: title,
                text: text,
                url: url
            });
            console.log('[PWA] Content shared successfully');
        } catch (err) {
            console.log('[PWA] Share cancelled or failed:', err);
        }
    } else {
        console.log('[PWA] Web Share API not supported');
        // Fallback: copy to clipboard
        navigator.clipboard.writeText(url);
        alert('Link copied to clipboard!');
    }
}

window.shareContent = shareContent;

// Log PWA capabilities
console.log('[PWA] Capabilities:');
console.log('  - Service Worker:', 'serviceWorker' in navigator);
console.log('  - Push Notifications:', 'Notification' in window);
console.log('  - Background Sync:', 'sync' in self.registration);
console.log('  - Web Share:', 'share' in navigator);
console.log('  - Vibration:', 'vibrate' in navigator);
console.log('  - Standalone Mode:', window.matchMedia('(display-mode: standalone)').matches);

// Initialize
console.log('[PWA] Initialized successfully');
