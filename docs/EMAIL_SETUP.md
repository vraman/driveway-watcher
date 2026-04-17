# Email Notification Setup

The parking detection system can send email alerts when vehicles park in the driveway.

## Features

- **Automatic Detection**: Sends emails when vehicles enter PARKING or PARKED state over the driveway
- **Cooldown Period**: Prevents spam by limiting to one email per vehicle every 5 minutes
- **Photo Attachments**: Includes annotated frame showing the vehicle
- **Scene Context**: Includes AI-generated scene description

## Setup

### 1. Gmail Setup (Recommended)

If using Gmail, you need to create an **App Password** (not your regular password):

1. Go to [Google Account Settings](https://myaccount.google.com)
2. Navigate to **Security** → **2-Step Verification** (enable if not already)
3. Scroll to **App passwords**
4. Generate new app password for "Mail"
5. Copy the 16-character password

### 2. Environment Variables

Set these environment variables before starting the pipeline:

```bash
# Required
export SENDER_EMAIL="your.email@gmail.com"
export SENDER_PASSWORD="your-16-char-app-password"
export RECIPIENT_EMAIL="recipient@example.com"

# Optional (defaults shown)
export SMTP_SERVER="smtp.gmail.com"
export SMTP_PORT="587"
```

### 3. Quick Start

```bash
# Set credentials
export SENDER_EMAIL="driveway.alerts@gmail.com"
export SENDER_PASSWORD="abcd efgh ijkl mnop"  # App password from Gmail
export RECIPIENT_EMAIL="homeowner@example.com"

# Start pipeline
./start_web.sh
```

## Configuration File (Alternative)

Instead of environment variables, create a `.env` file:

```bash
# Email configuration
SENDER_EMAIL=driveway.alerts@gmail.com
SENDER_PASSWORD=your-app-password-here
RECIPIENT_EMAIL=homeowner@example.com
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
```

Then load it before starting:

```bash
source .env
./start_web.sh
```

## Email Content

Emails include:

- **Subject**: "🚗 Vehicle Detected in Driveway - PARKED" (or PARKING)
- **Body**:
  - Timestamp
  - Vehicle ID (tracking number)
  - Status (PARKING or PARKED)
  - Bounding box coordinates
  - Scene description from AI
- **Attachment**: Photo of the vehicle with bounding box

### Example Email

```
Subject: 🚗 Vehicle Detected in Driveway - PARKED

Vehicle Detected in Driveway

Time: 2025-11-07 22:30:45
Vehicle ID: #2
Status: PARKED
Location: [1200, 600, 1800, 900]

Scene Description:
A residential driveway with a white sedan parked. The vehicle
appears to be stationary and positioned in the center of the
driveway.

---
Driveway Watcher Alert System
```

## Cooldown Behavior

- **First detection**: Email sent immediately when vehicle enters PARKING or PARKED state over driveway
- **Subsequent detections**: Emails for the same vehicle are suppressed for 5 minutes
- **Different vehicles**: Each vehicle has its own cooldown timer

## Troubleshooting

### No Emails Received

1. **Check credentials**:
   ```bash
   echo $SENDER_EMAIL
   echo $SENDER_PASSWORD
   echo $RECIPIENT_EMAIL
   ```

2. **Check logs** for email errors:
   ```bash
   tail -f web_pipeline.log | grep EmailNotifier
   ```

3. **Verify Gmail app password**:
   - Make sure it's an App Password, not your regular password
   - Remove any spaces in the password
   - 2-Step Verification must be enabled

### Emails Going to Spam

- Add sender email to your contacts
- Mark first email as "Not Spam"
- Check Gmail filters

### Authentication Errors

```
[EmailNotifier] Failed to send email: (535, b'5.7.8 Username and Password not accepted')
```

**Solution**: You're using your regular Gmail password instead of an App Password. Follow step 1 again.

### Too Many Emails

Increase the cooldown period in `gstreamer_web_pipeline.py`:

```python
email_notifier = EmailNotifier(
    cooldown_seconds=600.0  # 10 minutes instead of 5
)
```

## Other Email Providers

### Outlook/Hotmail

```bash
export SMTP_SERVER="smtp-mail.outlook.com"
export SMTP_PORT="587"
export SENDER_EMAIL="your.email@outlook.com"
export SENDER_PASSWORD="your-password"
```

### Yahoo Mail

```bash
export SMTP_SERVER="smtp.mail.yahoo.com"
export SMTP_PORT="587"
export SENDER_EMAIL="your.email@yahoo.com"
export SENDER_PASSWORD="your-app-password"
```

Note: Yahoo also requires app-specific passwords.

### Custom SMTP Server

```bash
export SMTP_SERVER="mail.example.com"
export SMTP_PORT="587"  # or 465 for SSL
export SENDER_EMAIL="alerts@example.com"
export SENDER_PASSWORD="your-password"
```

## Disable Email Notifications

Simply don't set the environment variables. The system will detect missing credentials and disable email notifications automatically:

```
[EmailNotifier] WARNING: Email credentials not configured.
```

## Security Notes

- **Never commit credentials** to git (use `.env` file and add it to `.gitignore`)
- Use app-specific passwords, not your main email password
- Consider creating a dedicated email account for alerts
- Emails contain snapshots from your camera - ensure recipient email is secure

## Testing

To test email notifications without waiting for a vehicle:

1. Set email credentials
2. Start the pipeline
3. Watch logs for parking events:
   ```bash
   tail -f web_pipeline.log | grep -E "Parking|Email"
   ```
4. Look for:
   ```
   [Parking] 🚨 Vehicle #X is PARKED over driveway - sending email
   [EmailNotifier] ✉️  Sent notification for vehicle #X (PARKED)
   ```

## Advanced Configuration

Edit `app/email_notifier.py` to customize:

- Email subject format
- Body template
- Image attachment settings
- Cooldown logic

Edit `app/parking_detector.py` to customize:

- When emails are triggered (e.g., only for PARKED, not PARKING)
- Driveway zone definition
- Detection thresholds
