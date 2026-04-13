/**
 * Driveway Watcher - Service Worker
 *
 * Provides offline capability, asset caching, and push notification support
 * for the Driveway Watcher Progressive Web App.
 */

const CACHE_VERSION = 'driveway-watcher-v1';
const CACHE_NAME = `${CACHE_VERSION}-static`;
const DATA_CACHE_NAME = `${CACHE_VERSION}-data`;

// Assets to cache on install
const STATIC_ASSETS = [
  '/',
  '/static/css/mobile.css',
  '/static/js/pwa.js',
  '/static/manifest.json',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png'
];

// API endpoints that should use network-first strategy
const API_ENDPOINTS = [
  '/stats',
  '/api/status',
  '/api/detections',
  '/api/settings'
];

/**
 * Install Event - Cache static assets
 */
self.addEventListener('install', (event) => {
  console.log('[ServiceWorker] Installing...');

  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => {
        console.log('[ServiceWorker] Caching static assets');
        return cache.addAll(STATIC_ASSETS);
      })
      .then(() => {
        console.log('[ServiceWorker] Installed successfully');
        return self.skipWaiting(); // Activate immediately
      })
      .catch((error) => {
        console.error('[ServiceWorker] Installation failed:', error);
      })
  );
});

/**
 * Activate Event - Clean up old caches
 */
self.addEventListener('activate', (event) => {
  console.log('[ServiceWorker] Activating...');

  event.waitUntil(
    caches.keys()
      .then((cacheNames) => {
        return Promise.all(
          cacheNames.map((cacheName) => {
            if (cacheName !== CACHE_NAME && cacheName !== DATA_CACHE_NAME) {
              console.log('[ServiceWorker] Deleting old cache:', cacheName);
              return caches.delete(cacheName);
            }
          })
        );
      })
      .then(() => {
        console.log('[ServiceWorker] Activated successfully');
        return self.clients.claim(); // Take control immediately
      })
  );
});

/**
 * Fetch Event - Serve from cache with network fallback
 *
 * Strategy:
 * - Static assets: Cache-first
 * - API calls: Network-first with cache fallback
 * - Video stream: Network-only (always fresh)
 */
self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);

  // Skip non-GET requests
  if (request.method !== 'GET') {
    return;
  }

  // Never cache video feed - always fetch fresh
  if (url.pathname === '/video_feed' || url.pathname.includes('/api/stream')) {
    return; // Use default browser fetch
  }

  // API endpoints: Network-first with cache fallback
  if (API_ENDPOINTS.some(endpoint => url.pathname.startsWith(endpoint))) {
    event.respondWith(networkFirstStrategy(request));
    return;
  }

  // Static assets: Cache-first with network fallback
  event.respondWith(cacheFirstStrategy(request));
});

/**
 * Cache-first strategy: Try cache, fall back to network
 */
async function cacheFirstStrategy(request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);

  if (cached) {
    console.log('[ServiceWorker] Serving from cache:', request.url);
    return cached;
  }

  try {
    const response = await fetch(request);

    // Cache successful responses
    if (response && response.status === 200) {
      cache.put(request, response.clone());
    }

    return response;
  } catch (error) {
    console.error('[ServiceWorker] Fetch failed:', error);

    // Return offline page if available
    const offlinePage = await cache.match('/');
    if (offlinePage) {
      return offlinePage;
    }

    throw error;
  }
}

/**
 * Network-first strategy: Try network, fall back to cache
 */
async function networkFirstStrategy(request) {
  const cache = await caches.open(DATA_CACHE_NAME);

  try {
    const response = await fetch(request);

    // Cache successful responses
    if (response && response.status === 200) {
      cache.put(request, response.clone());
    }

    return response;
  } catch (error) {
    console.warn('[ServiceWorker] Network failed, using cache:', request.url);
    const cached = await cache.match(request);

    if (cached) {
      return cached;
    }

    throw error;
  }
}

/**
 * Push Notification Event Handler
 *
 * Displays notifications when detection events occur
 */
self.addEventListener('push', (event) => {
  console.log('[ServiceWorker] Push notification received');

  let data = {};

  if (event.data) {
    try {
      data = event.data.json();
    } catch (e) {
      data = { title: 'Driveway Watcher', body: event.data.text() };
    }
  }

  const title = data.title || 'Vehicle Detected';
  const options = {
    body: data.body || 'A vehicle has been detected in your driveway',
    icon: '/static/icons/icon-192.png',
    badge: '/static/icons/icon-72.png',
    vibrate: [200, 100, 200],
    data: data.data || {},
    actions: [
      {
        action: 'view',
        title: 'View Live Feed'
      },
      {
        action: 'dismiss',
        title: 'Dismiss'
      }
    ],
    tag: 'driveway-detection',
    renotify: true,
    requireInteraction: false
  };

  event.waitUntil(
    self.registration.showNotification(title, options)
  );
});

/**
 * Notification Click Event Handler
 */
self.addEventListener('notificationclick', (event) => {
  console.log('[ServiceWorker] Notification clicked:', event.action);

  event.notification.close();

  if (event.action === 'view') {
    // Open or focus the app
    event.waitUntil(
      clients.matchAll({ type: 'window', includeUncontrolled: true })
        .then((clientList) => {
          // Focus existing window if available
          for (const client of clientList) {
            if (client.url === '/' && 'focus' in client) {
              return client.focus();
            }
          }

          // Open new window if no existing window
          if (clients.openWindow) {
            return clients.openWindow('/');
          }
        })
    );
  }
});

/**
 * Background Sync Event Handler (for future use)
 *
 * Can be used to queue SF311 reports or email notifications
 * when the device is offline
 */
self.addEventListener('sync', (event) => {
  console.log('[ServiceWorker] Background sync:', event.tag);

  if (event.tag === 'sync-detections') {
    event.waitUntil(syncDetections());
  }
});

/**
 * Sync detection data (placeholder for future implementation)
 */
async function syncDetections() {
  try {
    console.log('[ServiceWorker] Syncing detection data...');
    // Future: Send queued SF311 reports, sync detection logs, etc.
    return Promise.resolve();
  } catch (error) {
    console.error('[ServiceWorker] Sync failed:', error);
    throw error;
  }
}

/**
 * Message Event Handler - Communication with main app
 */
self.addEventListener('message', (event) => {
  console.log('[ServiceWorker] Message received:', event.data);

  if (event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }

  if (event.data && event.data.type === 'CACHE_URLS') {
    cacheUrls(event.data.urls);
  }
});

/**
 * Cache additional URLs dynamically
 */
async function cacheUrls(urls) {
  const cache = await caches.open(CACHE_NAME);
  await cache.addAll(urls);
  console.log('[ServiceWorker] Cached additional URLs:', urls);
}

console.log('[ServiceWorker] Loaded');
