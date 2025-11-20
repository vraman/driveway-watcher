/**
 * Detection History - Fetch and display vehicle detections with infinite scroll
 */

let historyRefreshInterval = null;
const HISTORY_REFRESH_INTERVAL = 30000; // 30 seconds
const ITEMS_PER_PAGE = 20;
let currentOffset = 0;
let isLoadingMore = false;
let hasMoreItems = true;

/**
 * Fetch detection history from API
 * @param {number} limit - Maximum number of detections to fetch
 * @param {number} offset - Starting offset for pagination
 */
async function fetchHistory(limit = ITEMS_PER_PAGE, offset = 0) {
    try {
        const url = `${CONFIG.API_URL}/api/detections?limit=${limit}`;
        console.log('[History] Fetching from:', url);
        const response = await authenticatedFetch(url);

        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }

        const data = await response.json();
        return data;
    } catch (error) {
        console.error('[History] Error fetching detections:', error);
        return null;
    }
}

/**
 * Render detection history cards
 * @param {Array} detections - Array of detection objects
 * @param {boolean} append - If true, append to existing list; if false, replace
 */
function renderHistory(detections, append = false) {
    const historyList = document.getElementById('history-list');
    const emptyState = document.getElementById('history-empty-state');

    if (!historyList) return;

    // Clear existing content if not appending
    if (!append) {
        historyList.innerHTML = '';
    }

    if (!detections || detections.length === 0) {
        if (!append) {
            emptyState.classList.add('show');
        }
        hasMoreItems = false;
        return;
    }

    emptyState.classList.remove('show');

    // Render each detection
    detections.forEach(detection => {
        const card = createHistoryCard(detection);
        historyList.appendChild(card);
    });

    // Update hasMoreItems flag
    hasMoreItems = detections.length === ITEMS_PER_PAGE;
}

/**
 * Create a history card element with thumbnail
 * @param {Object} detection - Detection object
 * @returns {HTMLElement} - Card element
 */
function createHistoryCard(detection) {
    const card = document.createElement('div');
    card.className = 'history-card';
    card.setAttribute('data-detection-id', detection.id);

    // Format timestamp
    const timestamp = formatTimestamp(detection.timestamp);

    // Get status badge color
    let statusClass = 'status-badge';
    let statusText = detection.approval_status || 'detected';

    if (detection.approval_status === 'approved') {
        statusClass += ' approved';
    } else if (detection.approval_status === 'rejected') {
        statusClass += ' rejected';
    } else {
        statusClass += ' pending';
    }

    // Build thumbnail URL from filename with auth token and cache-busting timestamp
    const token = getAuthToken();
    const cacheBuster = Date.now(); // Force reload on update
    const thumbnailSrc = detection.thumbnail && token
        ? `${CONFIG.API_URL}/static/thumbnails/${detection.thumbnail}?token=${encodeURIComponent(token)}&t=${cacheBuster}`
        : null;

    card.innerHTML = `
        ${thumbnailSrc ? `
        <div class="history-card-thumbnail">
            <img src="${thumbnailSrc}" alt="Detection" loading="lazy" onerror="this.parentElement.innerHTML='<div class=\\'history-card-no-image\\'>📸</div>'" />
        </div>
        ` : '<div class="history-card-thumbnail history-card-no-image">📸</div>'}

        <div class="history-card-content">
            <div class="history-card-header">
                <span class="history-timestamp">${timestamp}</span>
                <span class="${statusClass}">${statusText}</span>
            </div>

            <div class="history-card-details">
                <div class="history-detail">
                    <span class="detail-label">${detection.vehicle_type === 'Dog' ? '🐕' : '🚗'}</span>
                    <span class="detail-value">${detection.vehicle_type || 'Vehicle'}</span>
                </div>

                ${detection.make_model && detection.make_model !== 'Unknown' ? `
                <div class="history-detail">
                    <span class="detail-label">Make/Model</span>
                    <span class="detail-value">${detection.make_model.replace(/_/g, ' ')}</span>
                </div>
                ` : ''}

                ${detection.license_plate && detection.license_plate !== 'No plate detected' ? `
                <div class="history-detail">
                    <span class="detail-label">🏷️</span>
                    <span class="detail-value">${detection.license_plate}</span>
                </div>
                ` : ''}

                <div class="history-detail">
                    <span class="detail-label">📍</span>
                    <span class="detail-value ${detection.location === 'driveway' ? 'driveway-alert' : ''}">${detection.location === 'driveway' ? '⚠️ ' : ''}${detection.location}</span>
                </div>

                <div class="history-detail">
                    <span class="detail-label">State</span>
                    <span class="detail-value vehicle-state-${(detection.status || 'detected').toLowerCase()}">${detection.status || 'DETECTED'}</span>
                </div>
            </div>
        </div>
    `;

    return card;
}

/**
 * Format timestamp to readable format
 * @param {string} timestamp - ISO timestamp string
 * @returns {string} - Formatted timestamp
 */
function formatTimestamp(timestamp) {
    const date = new Date(timestamp);
    const now = new Date();
    const diffMs = now - date;
    const diffMins = Math.floor(diffMs / 60000);
    const diffHours = Math.floor(diffMs / 3600000);
    const diffDays = Math.floor(diffMs / 86400000);

    if (diffMins < 1) {
        return 'Just now';
    } else if (diffMins < 60) {
        return `${diffMins}m ago`;
    } else if (diffHours < 24) {
        return `${diffHours}h ago`;
    } else if (diffDays === 1) {
        return 'Yesterday';
    } else if (diffDays < 7) {
        return `${diffDays}d ago`;
    } else {
        return date.toLocaleDateString();
    }
}

/**
 * Load initial history
 */
async function refreshHistory() {
    console.log('[History] Refreshing...');
    currentOffset = 0;
    hasMoreItems = true;

    const data = await fetchHistory(ITEMS_PER_PAGE, 0);
    console.log('[History] Fetch result:', data);

    if (data && data.detections) {
        renderHistory(data.detections, false);
        console.log(`[History] Loaded ${data.detections.length} detections`);
    } else {
        console.error('[History] No data or no detections property:', data);
    }
}

/**
 * Load more items (for infinite scroll)
 */
async function loadMore() {
    if (isLoadingMore || !hasMoreItems) return;

    isLoadingMore = true;
    currentOffset += ITEMS_PER_PAGE;

    console.log(`[History] Loading more from offset ${currentOffset}`);

    const data = await fetchHistory(ITEMS_PER_PAGE, currentOffset);

    if (data && data.detections) {
        renderHistory(data.detections, true); // append = true
        console.log(`[History] Loaded ${data.detections.length} more detections`);
    }

    isLoadingMore = false;
}

/**
 * Setup infinite scroll
 */
function setupInfiniteScroll() {
    const historyTab = document.getElementById('history-tab');

    if (!historyTab) return;

    historyTab.addEventListener('scroll', () => {
        const scrollHeight = historyTab.scrollHeight;
        const scrollTop = historyTab.scrollTop;
        const clientHeight = historyTab.clientHeight;

        // Load more when scrolled to 80% of the way down
        if (scrollTop + clientHeight >= scrollHeight * 0.8) {
            loadMore();
        }
    });

    console.log('[History] Infinite scroll enabled');
}

/**
 * Start auto-refresh
 */
function startHistoryAutoRefresh() {
    if (historyRefreshInterval) return;

    historyRefreshInterval = setInterval(() => {
        refreshHistory();
    }, HISTORY_REFRESH_INTERVAL);

    console.log('[History] Auto-refresh started (30s interval)');
}

/**
 * Stop auto-refresh
 */
function stopHistoryAutoRefresh() {
    if (historyRefreshInterval) {
        clearInterval(historyRefreshInterval);
        historyRefreshInterval = null;
        console.log('[History] Auto-refresh stopped');
    }
}

/**
 * Initialize history - called by auth.js after login
 */
function initHistory() {
    console.log('[History] Initializing...');
    // Initial load
    refreshHistory();

    // Setup infinite scroll
    setupInfiniteScroll();

    // Start auto-refresh
    startHistoryAutoRefresh();
}

/**
 * Handle real-time detection updates from WebSocket
 * @param {Object} message - WebSocket message with type and detection
 */
window.handleHistoryUpdate = function(message) {
    console.log('[History] Received real-time update:', message.type);

    const historyList = document.getElementById('history-list');
    if (!historyList) return;

    const detection = message.detection;

    if (message.type === 'detection_added') {
        // New detection - add card at the top
        console.log('[History] Adding new detection:', detection.id);
        const card = createHistoryCard(detection);
        historyList.insertBefore(card, historyList.firstChild);
    } else if (message.type === 'detection_updated') {
        // Update existing detection
        console.log('[History] Updating detection:', detection.id);
        const existingCard = historyList.querySelector(`[data-detection-id="${detection.id}"]`);

        if (existingCard) {
            // Replace existing card
            const newCard = createHistoryCard(detection);
            existingCard.replaceWith(newCard);
        } else {
            // Card not found, might be off-screen, just refresh later
            console.log('[History] Detection not in current view, will refresh on next cycle');
        }
    }
};

// Module loaded
console.log('[History] Module loaded');

// Don't auto-initialize on page load - wait for authentication
// Will be initialized by auth.js after login

// Export for global access
window.refreshHistory = refreshHistory;
window.startHistoryAutoRefresh = startHistoryAutoRefresh;
window.stopHistoryAutoRefresh = stopHistoryAutoRefresh;
