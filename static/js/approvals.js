/**
 * Driveway Watcher - Approvals WebSocket Client
 * Handles real-time detection approvals and status updates
 */

class ApprovalsClient {
    constructor(apiUrl) {
        this.apiUrl = apiUrl;
        this.wsUrl = apiUrl.replace('http://', 'ws://').replace('https://', 'wss://');
        this.ws = null;
        this.reconnectDelay = 1000;
        this.maxReconnectDelay = 30000;
        this.isConnected = false;

        // Detection storage
        this.detections = new Map(); // detection_id -> detection object

        // DOM elements
        this.approvalsList = document.getElementById('approvals-list');
        this.template = document.getElementById('detection-card-template');

        console.log('[Approvals] Initialized with API:', apiUrl);
    }

    async init() {
        // Load pending detections first
        await this.loadPendingDetections();

        // Connect to WebSocket for real-time updates
        this.connect();
    }

    async loadPendingDetections() {
        try {
            console.log('[Approvals] Loading pending detections...');

            const response = await authenticatedFetch(`${this.apiUrl}/api/detections/pending`);
            const data = await response.json();

            console.log(`[Approvals] Loaded ${data.detections.length} pending detections`);

            data.detections.forEach(detection => {
                this.addDetectionCard(detection);
            });

            updatePendingCount(this.detections.size);

        } catch (error) {
            console.error('[Approvals] Error loading pending detections:', error);
            showToast('Failed to load pending detections', 'error');
        }
    }

    connect() {
        try {
            console.log('[Approvals] Connecting to API WebSocket...');

            this.ws = new WebSocket(`${this.wsUrl}/ws/detections`);

            this.ws.onopen = () => {
                console.log('[Approvals] Connected to API WebSocket');
                this.isConnected = true;
                this.reconnectDelay = 1000;
                updateConnectionStatus(true, 'Connected');

                // Send ping periodically to keep connection alive
                this.startPingInterval();
            };

            this.ws.onmessage = (event) => {
                this.handleMessage(event.data);
            };

            this.ws.onerror = (error) => {
                console.error('[Approvals] WebSocket error:', error);
            };

            this.ws.onclose = () => {
                console.log('[Approvals] Disconnected from API WebSocket');
                this.isConnected = false;
                this.stopPingInterval();
                updateConnectionStatus(false, 'Reconnecting...');
                this.scheduleReconnect();
            };

        } catch (error) {
            console.error('[Approvals] Connection error:', error);
            this.scheduleReconnect();
        }
    }

    handleMessage(data) {
        try {
            // Ignore pong responses
            if (data === 'pong') {
                return;
            }

            const message = JSON.parse(data);
            console.log('[Approvals] Message received:', message.type);

            switch (message.type) {
                case 'new_detection':
                    this.handleNewDetection(message.detection);
                    break;

                case 'status_update':
                    this.handleStatusUpdate(message.detection_id, message.status, message.message);
                    break;

                case 'completed':
                    this.handleCompleted(message.detection_id, message.result);
                    break;

                case 'detection_added':
                case 'detection_updated':
                    // Forward to history module if it exists
                    if (typeof window.handleHistoryUpdate === 'function') {
                        window.handleHistoryUpdate(message);
                    }
                    break;

                default:
                    console.warn('[Approvals] Unknown message type:', message.type);
            }

        } catch (error) {
            console.error('[Approvals] Error handling message:', error, 'Data:', data);
        }
    }

    handleNewDetection(detection) {
        console.log('[Approvals] New detection:', detection.id);

        // Add to UI
        this.addDetectionCard(detection);

        // Update count
        updatePendingCount(this.detections.size);

        // Show notification
        showToast(`New vehicle detected: ${detection.vehicle_make_model || 'Unknown'}`, 'info');

        // Haptic feedback and notification
        if ('vibrate' in navigator) {
            navigator.vibrate([200, 100, 200]);
        }

        // Browser notification (if enabled at both browser and app level)
        if ('Notification' in window) {
            console.log('[Approvals] Notification permission:', Notification.permission);

            // Check if notifications are fully enabled (browser + app preference)
            if (typeof areNotificationsEnabled === 'function' && areNotificationsEnabled()) {
                console.log('[Approvals] Sending browser notification');
                try {
                    const notification = new Notification('🚗 Vehicle Detected', {
                        body: `${detection.vehicle_make_model || 'Unknown vehicle'}\n${detection.license_plate || 'No plate'}`,
                        icon: '/icons/icon-192.png',
                        badge: '/icons/icon-72.png',
                        tag: 'vehicle-detection',
                        requireInteraction: false,
                        vibrate: [200, 100, 200]
                    });

                    // Auto-close after 10 seconds
                    setTimeout(() => notification.close(), 10000);

                    // Switch to approvals tab when clicked
                    notification.onclick = () => {
                        window.focus();
                        switchTab('approvals-tab');
                        notification.close();
                    };

                    console.log('[Approvals] Browser notification sent');
                } catch (error) {
                    console.error('[Approvals] Error sending notification:', error);
                }
            } else if (Notification.permission === 'granted') {
                console.log('[Approvals] Notifications disabled at app level');
            } else if (Notification.permission === 'default') {
                console.log('[Approvals] Notification permission not yet requested');
                // Show button to enable notifications
                const notifBtn = document.getElementById('notification-btn');
                if (notifBtn) {
                    notifBtn.style.display = 'block';
                }
            } else {
                console.log('[Approvals] Notification permission denied');
            }
        }
    }

    handleStatusUpdate(detectionId, status, message) {
        console.log('[Approvals] Status update:', detectionId, status);

        const card = document.querySelector(`[data-detection-id="${detectionId}"]`);
        if (!card) return;

        const statusBadge = card.querySelector('.status-badge');
        const actions = card.querySelector('.card-actions');

        // Update badge
        statusBadge.textContent = status;
        statusBadge.className = `status-badge ${status}`;

        // Disable/hide actions for non-pending statuses
        if (status !== 'pending') {
            actions.style.display = 'none';
        }

        // Show toast for important status changes
        if (status === 'filing') {
            showToast('Filing 311 report...', 'info');
        }
    }

    handleCompleted(detectionId, result) {
        console.log('[Approvals] Completed:', detectionId);

        const card = document.querySelector(`[data-detection-id="${detectionId}"]`);
        if (!card) return;

        // Update status
        const statusBadge = card.querySelector('.status-badge');
        statusBadge.textContent = 'completed';
        statusBadge.className = 'status-badge completed';

        // Hide actions
        const actions = card.querySelector('.card-actions');
        actions.style.display = 'none';

        // Remove from pending after animation
        setTimeout(() => {
            card.style.animation = 'slideUp 0.5s ease-out';
            setTimeout(() => {
                this.detections.delete(detectionId);
                card.remove();
                updatePendingCount(this.detections.size);
            }, 500);
        }, 2000);

        // Show success notification
        const confirmationNumber = result.confirmation_number || 'Unknown';
        showToast(`✓ 311 Report Filed: ${confirmationNumber}`, 'success', 5000);

        // Haptic feedback
        if ('vibrate' in navigator) {
            navigator.vibrate([100, 50, 100, 50, 100]);
        }
    }

    addDetectionCard(detection) {
        // Check if already exists
        if (this.detections.has(detection.id)) {
            console.log('[Approvals] Detection already exists:', detection.id);
            return;
        }

        // Store detection
        this.detections.set(detection.id, detection);

        // Clone template
        const card = this.template.content.cloneNode(true);
        const cardElement = card.querySelector('.detection-card');

        // Set data
        cardElement.setAttribute('data-detection-id', detection.id);

        // Set image
        const img = card.querySelector('.card-image img');
        img.src = `data:image/jpeg;base64,${detection.image_base64}`;
        img.alt = `Detection ${detection.vehicle_make_model || 'Unknown'}`;

        // Set vehicle info
        card.querySelector('.vehicle-info').textContent =
            detection.vehicle_make_model || 'Unknown Vehicle';

        // Set status
        const statusBadge = card.querySelector('.status-badge');
        statusBadge.textContent = detection.approval_status || 'pending';
        statusBadge.className = `status-badge ${detection.approval_status || 'pending'}`;

        // Set plate
        card.querySelector('.plate-info').textContent =
            detection.license_plate || 'No plate detected';

        // Set description
        card.querySelector('.scene-description').textContent =
            detection.scene_description || 'No description available';

        // Set timestamp
        card.querySelector('.timestamp').textContent = formatTimestamp(detection.timestamp);

        // Set up action buttons
        const approveBtn = card.querySelector('.btn-approve');
        const rejectBtn = card.querySelector('.btn-reject');

        approveBtn.addEventListener('click', () => this.approveDetection(detection.id));
        rejectBtn.addEventListener('click', () => this.rejectDetection(detection.id));

        // Add to list
        this.approvalsList.prepend(cardElement);

        console.log('[Approvals] Added detection card:', detection.id);
    }

    async approveDetection(detectionId) {
        try {
            console.log('[Approvals] Approving detection:', detectionId);

            // Disable buttons
            const card = document.querySelector(`[data-detection-id="${detectionId}"]`);
            const approveBtn = card.querySelector('.btn-approve');
            const rejectBtn = card.querySelector('.btn-reject');

            approveBtn.disabled = true;
            rejectBtn.disabled = true;
            approveBtn.innerHTML = '<span class="loading-spinner"></span> Filing...';

            // Send approval request
            const response = await authenticatedFetch(`${this.apiUrl}/api/detections/${detectionId}/approve`, {
                method: 'POST'
            });

            if (!response.ok) {
                throw new Error('Approval request failed');
            }

            const data = await response.json();
            console.log('[Approvals] Approval response:', data);

            // Update status (WebSocket will also send update)
            const statusBadge = card.querySelector('.status-badge');
            statusBadge.textContent = 'approved';
            statusBadge.className = 'status-badge approved';

            showToast('✓ Approved - Filing 311 report', 'success');

            // Haptic feedback
            if ('vibrate' in navigator) {
                navigator.vibrate(50);
            }

        } catch (error) {
            console.error('[Approvals] Error approving detection:', error);
            showToast('Failed to approve detection', 'error');

            // Re-enable buttons
            const card = document.querySelector(`[data-detection-id="${detectionId}"]`);
            const approveBtn = card.querySelector('.btn-approve');
            const rejectBtn = card.querySelector('.btn-reject');

            approveBtn.disabled = false;
            rejectBtn.disabled = false;
            approveBtn.innerHTML = `
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor">
                    <polyline points="20 6 9 17 4 12"></polyline>
                </svg>
                Approve & File 311
            `;
        }
    }

    async rejectDetection(detectionId) {
        try {
            console.log('[Approvals] Rejecting detection:', detectionId);

            // Send rejection request
            const response = await authenticatedFetch(`${this.apiUrl}/api/detections/${detectionId}/reject`, {
                method: 'POST'
            });

            if (!response.ok) {
                throw new Error('Rejection request failed');
            }

            // Remove card
            const card = document.querySelector(`[data-detection-id="${detectionId}"]`);
            card.style.animation = 'slideUp 0.3s ease-out';

            setTimeout(() => {
                this.detections.delete(detectionId);
                card.remove();
                updatePendingCount(this.detections.size);
            }, 300);

            showToast('Detection rejected', 'info');

            // Haptic feedback
            if ('vibrate' in navigator) {
                navigator.vibrate(30);
            }

        } catch (error) {
            console.error('[Approvals] Error rejecting detection:', error);
            showToast('Failed to reject detection', 'error');
        }
    }

    startPingInterval() {
        this.pingInterval = setInterval(() => {
            if (this.isConnected && this.ws && this.ws.readyState === WebSocket.OPEN) {
                this.ws.send('ping');
            }
        }, 30000); // Ping every 30 seconds
    }

    stopPingInterval() {
        if (this.pingInterval) {
            clearInterval(this.pingInterval);
            this.pingInterval = null;
        }
    }

    scheduleReconnect() {
        setTimeout(() => {
            if (!this.isConnected) {
                console.log('[Approvals] Attempting to reconnect...');
                this.connect();
            }
        }, this.reconnectDelay);

        // Exponential backoff
        this.reconnectDelay = Math.min(
            this.reconnectDelay * 1.5,
            this.maxReconnectDelay
        );
    }

    disconnect() {
        this.stopPingInterval();
        if (this.ws) {
            this.ws.close();
            this.ws = null;
        }
        this.isConnected = false;
    }
}

// Initialize approvals client
const approvalsClient = new ApprovalsClient(CONFIG.API_URL);
approvalsClient.isInitialized = false;

// Don't auto-initialize - wait for authentication
// Will be initialized by auth.js after login

console.log('[Approvals] Module loaded');
