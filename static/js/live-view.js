/**
 * Driveway Watcher - Live View MJPEG Client
 * Connects to CV backend for real-time annotated video stream via MJPEG
 */

class LiveViewClient {
    constructor(cvBackendUrl) {
        this.cvBackendUrl = cvBackendUrl;
        this.isConnected = false;
        this.statusCheckInterval = null;

        // DOM elements
        this.videoFeed = document.getElementById('live-feed');
        this.fpsDisplay = document.getElementById('fps-display');
        this.videoStatus = document.getElementById('video-status');

        console.log('[LiveView] Initialized with URL:', cvBackendUrl);
    }

    connect() {
        console.log('[LiveView] Connecting to CV backend MJPEG stream...');
        this.videoStatus.textContent = 'Connecting...';

        // Set MJPEG stream as image source with auth token
        // Add timestamp to prevent caching
        const token = getAuthToken();
        if (!token) {
            console.error('[LiveView] No auth token available');
            return;
        }

        // For MJPEG streams in img tags, we can't set Authorization header directly
        // So pass the token as a query parameter
        this.videoFeed.src = `${CONFIG.API_URL}/video_feed?token=${encodeURIComponent(token)}&t=${Date.now()}`;

        // Handle image load events
        this.videoFeed.onload = () => {
            if (!this.isConnected) {
                console.log('[LiveView] Connected to video stream');
                this.isConnected = true;
                this.videoStatus.textContent = 'Live';
                updateConnectionStatus(true, 'Connected');
            }
        };

        this.videoFeed.onerror = () => {
            console.error('[LiveView] Error loading video stream');
            this.isConnected = false;
            this.videoStatus.textContent = 'Disconnected';
            updateConnectionStatus(false, 'Reconnecting...');

            // Retry connection after 3 seconds
            setTimeout(() => {
                console.log('[LiveView] Retrying connection...');
                const token = getAuthToken();
                if (token) {
                    this.videoFeed.src = `${CONFIG.API_URL}/video_feed?token=${encodeURIComponent(token)}&t=${Date.now()}`;
                }
            }, 3000);
        };

        // Poll API status for FPS and connection info
        this.startStatusPolling();
    }

    async checkStatus() {
        try {
            const response = await authenticatedFetch(`${CONFIG.API_URL}/stats`);
            if (response.ok) {
                const data = await response.json();

                // Update FPS display
                const fps = data.fps ? data.fps.toFixed(1) : '0.0';
                this.fpsDisplay.textContent = `${fps} FPS`;

                // Consider connected if we're getting any stats response
                if (!this.isConnected) {
                    this.isConnected = true;
                    this.videoStatus.textContent = 'Live';
                    updateConnectionStatus(true, 'Connected');
                    console.log('[LiveView] Status check successful - connected');
                }
            }
        } catch (error) {
            console.error('[LiveView] Status check failed:', error);
            // Don't change global connection status - video might still work
            // Only update local video status
            this.videoStatus.textContent = 'No Stats';
            this.fpsDisplay.textContent = '-- FPS';
        }
    }

    startStatusPolling() {
        // Do immediate status check for faster initial feedback
        this.checkStatus();

        // Poll every 2 seconds
        this.statusCheckInterval = setInterval(() => this.checkStatus(), 2000);
    }

    disconnect() {
        if (this.statusCheckInterval) {
            clearInterval(this.statusCheckInterval);
            this.statusCheckInterval = null;
        }
        this.videoFeed.src = '';
        this.isConnected = false;
    }
}

// Initialize live view client
// Note: CV backend uses MJPEG at /video_feed, not WebSocket
const liveView = new LiveViewClient(CONFIG.CV_BACKEND_URL);
liveView.isInitialized = false;

// Add init method for auth.js to call
liveView.init = function() {
    // Connect immediately - no artificial delay
    this.connect();
    this.isInitialized = true;
};

// Don't auto-initialize - wait for authentication
// Will be initialized by auth.js after login

console.log('[LiveView] Module loaded');
