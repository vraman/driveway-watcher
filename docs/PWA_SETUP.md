# Driveway Watcher PWA Setup Guide

This guide covers installing and using Driveway Watcher as a Progressive Web App (PWA) on your iPhone or other devices.

## Table of Contents

- [What is a PWA?](#what-is-a-pwa)
- [Installing on iPhone](#installing-on-iphone)
- [Installing on Android](#installing-on-android)
- [Installing on Desktop](#installing-on-desktop)
- [Local Development Setup](#local-development-setup)
- [HTTPS Requirement](#https-requirement)
- [API Documentation](#api-documentation)
- [Troubleshooting](#troubleshooting)
- [Future: Native iOS App](#future-native-ios-app)

## What is a PWA?

A Progressive Web App combines the best of web and native apps:

- **Installable**: Add to home screen like a native app
- **Offline capable**: Works without internet (cached UI)
- **Push notifications**: Receive alerts for detections
- **Fast**: Cached assets load instantly
- **Responsive**: Optimized for all screen sizes
- **No app store**: Install directly from Safari/Chrome

## Installing on iPhone

### Prerequisites

- iPhone running iOS 11.3 or later
- Safari browser (required for iOS PWA installation)
- HTTPS connection (see [HTTPS Requirement](#https-requirement))

### Installation Steps

1. **Open in Safari**
   - Navigate to your Driveway Watcher server (e.g., `https://your-server:5000`)
   - **Important**: Must use Safari, not Chrome or other browsers

2. **Tap the Share Button**
   - Look for the share icon (square with arrow pointing up) at the bottom of Safari
   - It's in the middle of the bottom toolbar

3. **Select "Add to Home Screen"**
   - Scroll down in the share menu
   - Tap "Add to Home Screen"

4. **Customize and Add**
   - You can edit the name (default: "Driveway Watcher")
   - Tap "Add" in the top right corner

5. **Launch the App**
   - Find the Driveway Watcher icon on your home screen
   - Tap to launch in standalone mode (no Safari UI)

### What You Get on iPhone

- Home screen icon with custom branding
- Full-screen experience (no browser chrome)
- Splash screen on launch
- Native-like navigation
- Works in landscape and portrait
- Pull-to-refresh gesture
- Offline capability for cached pages

## Installing on Android

1. Open Chrome browser
2. Navigate to your Driveway Watcher server
3. Tap the menu (three dots) in the top right
4. Select "Add to Home screen" or "Install app"
5. Confirm the installation

## Installing on Desktop

### Chrome, Edge, or Brave

1. Visit your Driveway Watcher server
2. Look for the install icon in the address bar (⊕ or computer icon)
3. Click "Install" when prompted
4. App will open in its own window

### Safari (macOS)

Not currently supported on macOS Safari.

## Local Development Setup

### Running the Server

```bash
# Start the GStreamer pipeline with web server
python gstreamer_web_pipeline.py

# Or run web server standalone (for testing)
python web_server.py
```

The server will start on `http://localhost:5000`

### Testing PWA Features Locally

**Without HTTPS** (localhost only):
- PWA features work on `localhost` even without HTTPS
- Service worker will register
- Cannot test push notifications without HTTPS

**With HTTPS** (recommended):
- Use ngrok or Tailscale for remote access
- Full PWA functionality including push notifications

## HTTPS Requirement

PWAs require HTTPS except for `localhost`. Here are your options:

### Option 1: ngrok (Quick Testing)

```bash
# Install ngrok
brew install ngrok

# Start tunnel
ngrok http 5000

# Use the HTTPS URL provided (e.g., https://abc123.ngrok.io)
```

**Pros**: Quick setup, free tier available
**Cons**: URL changes each restart, requires ngrok account

### Option 2: Tailscale (Recommended for Remote Access)

```bash
# Install Tailscale
brew install tailscale

# Start Tailscale
sudo tailscale up

# Enable HTTPS (Magic DNS)
tailscale serve https / http://localhost:5000
```

**Pros**: Permanent URL, secure, private network
**Cons**: Requires Tailscale on all devices

### Option 3: Self-Signed Certificate (Local Network)

```bash
# Generate certificate
openssl req -x509 -newkey rsa:4096 -keyout key.pem -out cert.pem -days 365 -nodes

# Run Flask with HTTPS
# (Update web_server.py to use SSL context)
```

**Pros**: Works on local network
**Cons**: Browser warnings, certificate management

### Option 4: Reverse Proxy with Let's Encrypt

Use Nginx with Let's Encrypt for production deployment.

## API Documentation

The PWA uses clean REST APIs that are also suitable for future native iOS app development.

### Base URL

```
http://your-server:5000/api
```

### Endpoints

#### GET /api/status

Pipeline status and basic info.

**Response:**
```json
{
  "pipeline_running": true,
  "fps": 15.2,
  "uptime_seconds": 3600,
  "last_detection": "2025-11-08T14:30:00",
  "total_detections": 42
}
```

#### GET /api/detections

Recent detection events.

**Query Parameters:**
- `limit` (int): Max results to return (default: 20)
- `hours` (int): Time window in hours (default: 24)

**Example:**
```
GET /api/detections?limit=10&hours=12
```

**Response:**
```json
{
  "detections": [
    {
      "id": 1,
      "timestamp": "2025-11-08T14:30:00",
      "vehicle_type": "car",
      "make_model": "White Toyota Camry",
      "license_plate": "ABC123",
      "location": "driveway",
      "status": "parked"
    }
  ],
  "total": 10,
  "limit": 10
}
```

#### GET /api/latest-frame

Returns the latest annotated frame as JPEG.

**Response:** Image (JPEG)

**Example:**
```html
<img src="/api/latest-frame" alt="Latest frame">
```

#### GET /api/stream

Live MJPEG video stream (alias for `/video_feed`).

**Response:** multipart/x-mixed-replace stream

#### GET /api/settings

Get current settings.

**Response:**
```json
{
  "notifications_enabled": true,
  "sf311_enabled": false,
  "email_enabled": true,
  "polygon_points": [[100, 100], [200, 100], [200, 200], [100, 200]]
}
```

#### POST /api/settings

Update settings.

**Request Body:**
```json
{
  "notifications_enabled": false,
  "sf311_enabled": true
}
```

**Response:**
```json
{
  "success": true,
  "settings": { ... }
}
```

### Legacy Endpoints

- `GET /` - Main web interface
- `GET /video_feed` - MJPEG stream
- `GET /stats` - Basic stats (legacy)

## Troubleshooting

### PWA Install Banner Not Showing

**Problem**: Install banner doesn't appear on iPhone.

**Solutions**:
1. Make sure you're using Safari (required on iOS)
2. Verify HTTPS is enabled (except localhost)
3. Check that `manifest.json` is accessible: `https://your-server/static/manifest.json`
4. Look in browser console for errors
5. Try the manual "Add to Home Screen" method

### Service Worker Not Registering

**Problem**: Console shows "Service Worker registration failed"

**Solutions**:
1. Check HTTPS requirement
2. Verify `/static/sw.js` is accessible
3. Look for JavaScript errors in console
4. Clear browser cache and try again
5. Check that `static` folder exists and has correct permissions

### Video Stream Not Loading

**Problem**: Video player shows error or blank screen

**Solutions**:
1. Verify GStreamer pipeline is running
2. Check `/video_feed` endpoint directly in browser
3. Look for errors in server logs
4. Try refreshing the page
5. Check that `annotated_frame_queue` is receiving frames

### App Not Working Offline

**Problem**: App shows errors when offline

**Solutions**:
1. Visit app while online first (to cache assets)
2. Check service worker is registered in DevTools
3. Video stream requires online connection (expected behavior)
4. Only static UI works offline, not live stream

### Push Notifications Not Working

**Problem**: Not receiving notifications

**Solutions**:
1. Grant notification permission when prompted
2. Check that HTTPS is enabled (required for push)
3. Verify notification permission in browser settings
4. Currently only local notifications work (server push coming in Phase 2)

### Slow Performance on Mobile

**Problem**: App laggy on iPhone

**Solutions**:
1. Check network connection strength
2. Reduce video quality in pipeline settings
3. Close other apps to free memory
4. Restart the app
5. Try landscape mode for better video experience

### Icons Not Showing

**Problem**: Home screen icon is blank or generic

**Solutions**:
1. Regenerate icons: `python generate_pwa_icons.py`
2. Check that `static/icons/` directory exists
3. Verify icons are accessible: `https://your-server/static/icons/icon-192.png`
4. Clear browser cache
5. Reinstall the app

## Testing Checklist

Use this checklist to verify PWA functionality:

### Basic Functionality
- [ ] Web UI loads correctly
- [ ] Video stream displays
- [ ] Stats update in real-time
- [ ] Mobile responsive (test at 390px, 768px, 1920px)
- [ ] No console errors

### PWA Features
- [ ] Service worker registers successfully
- [ ] Manifest is valid (use https://manifest-validator.appspot.com)
- [ ] Icons load correctly (all sizes)
- [ ] Install prompt appears (or can be triggered manually)
- [ ] App installs on home screen
- [ ] Standalone mode works (no browser UI)
- [ ] Offline mode shows cached UI

### Mobile Features
- [ ] Touch targets are at least 44x44pt
- [ ] Pull-to-refresh works
- [ ] Viewport scales correctly
- [ ] Safe area insets work (iPhone notch)
- [ ] Landscape mode layout adapts
- [ ] Haptic feedback on button clicks

### API Endpoints
- [ ] GET /api/status returns correct data
- [ ] GET /api/detections works with query params
- [ ] GET /api/latest-frame returns image
- [ ] GET /api/settings returns settings
- [ ] POST /api/settings updates settings
- [ ] GET /api/stream serves video

### Lighthouse Audit
- [ ] PWA score > 80
- [ ] Performance score > 70
- [ ] Accessibility score > 90
- [ ] Best Practices score > 80

Run Lighthouse:
```
Chrome DevTools > Lighthouse > Generate Report
```

## Future: Native iOS App

This PWA implementation establishes the foundation for a future native iOS app.

### API Foundation

The REST API endpoints are designed to work seamlessly with a native Swift app:

```swift
// Swift example
let url = URL(string: "https://your-server/api/status")!
URLSession.shared.dataTask(with: url) { data, response, error in
    // Handle response
}
```

### Migration Path

When building the native iOS app, you can:

1. **Reuse the backend API** - No changes needed
2. **Port UI logic** - Swift UI components similar to web UI
3. **Add native features**:
   - Background refresh
   - Home screen widgets
   - Better notification handling
   - Face ID/Touch ID for security
   - ARKit integration (future)
   - Watch app integration

### Advantages of Native App

- Better performance (native rendering)
- Full access to iOS APIs
- App Store distribution
- Better offline support
- Native navigation patterns
- Integration with iOS ecosystem

### PWA vs Native Comparison

| Feature | PWA | Native iOS |
|---------|-----|------------|
| Installation | Direct (no app store) | App Store |
| Updates | Automatic | User controlled |
| Push Notifications | Limited | Full support |
| Offline | Basic caching | Full offline DB |
| Performance | Good | Excellent |
| Development | Web technologies | Swift/SwiftUI |
| Distribution | Self-hosted | App Store |

## Advanced Configuration

### Custom Domain

To use a custom domain with HTTPS:

1. Set up DNS to point to your server
2. Install certificate (Let's Encrypt recommended)
3. Update manifest.json with your domain
4. Test installation

### Customizing Icons

To customize the app icons:

1. Edit `generate_pwa_icons.py`
2. Change colors, graphics, or text
3. Regenerate: `python generate_pwa_icons.py`
4. Clear cache and reinstall app

### Adding Screenshots

For better app listing (in browser install prompts):

1. Take screenshots of the app
2. Save as `static/icons/screenshot-mobile.png` (390x844)
3. Save as `static/icons/screenshot-desktop.png` (1920x1080)
4. Update manifest.json references

### Modifying Service Worker Cache

To change what's cached offline:

Edit `static/sw.js`:
```javascript
const STATIC_ASSETS = [
  '/',
  '/static/css/mobile.css',
  '/static/js/pwa.js',
  // Add more files here
];
```

## Resources

### Documentation
- [MDN PWA Guide](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps)
- [iOS PWA Support](https://webkit.org/blog/7929/service-workers-and-progressive-web-apps/)
- [Web App Manifest](https://developer.mozilla.org/en-US/docs/Web/Manifest)

### Testing Tools
- [Lighthouse](https://developers.google.com/web/tools/lighthouse)
- [Manifest Validator](https://manifest-validator.appspot.com)
- [PWA Builder](https://www.pwabuilder.com)

### Getting Help

If you encounter issues:

1. Check this troubleshooting guide
2. Review browser console for errors
3. Check server logs: `tail -f web_pipeline.log`
4. Verify network connectivity
5. Try clearing cache and reinstalling

## Version History

- **v1.0** - Initial PWA implementation
  - Service worker with offline caching
  - iOS/Android installability
  - REST API foundation
  - Mobile-responsive design
  - Pull-to-refresh
  - Install prompts

## Next Steps

After installing the PWA:

1. **Grant Permissions**
   - Notifications (for detection alerts)
   - Location (if needed for geofencing)

2. **Test Features**
   - Verify video stream works
   - Test in offline mode
   - Try pull-to-refresh
   - Check in both orientations

3. **Customize Settings**
   - Use `/api/settings` to configure
   - Enable/disable SF311 reports
   - Adjust notification preferences

4. **Monitor Performance**
   - Check stats regularly
   - Review detection history
   - Watch for any errors

Enjoy your Driveway Watcher PWA!
