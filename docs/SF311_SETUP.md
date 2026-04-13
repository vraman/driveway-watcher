# SF311 Automated Report Submission

Automatically submit SF311 blocked driveway reports when vehicles park over your driveway polygon.

## Features

- **Automated Form Submission**: Uses Playwright to fill and submit SF311 forms
- **Smart Cooldown**: Only submits once per vehicle every 5 minutes (prevents spam)
- **Rich Data**: Includes license plate, make/model, scene description, and annotated photo
- **Background Processing**: Runs in separate thread, doesn't block main pipeline
- **Resilient**: Best-effort pattern handles form variations gracefully
- **Configurable**: Enable/disable via environment variables

## How It Works

1. **Detection**: Vehicle enters PARKED state over driveway polygon
2. **Data Collection**: System gathers license plate, make/model, scene description
3. **Queue Submission**: Form submission queued in background thread
4. **Browser Automation**: Playwright opens browser and fills SF311 form
5. **Upload Photo**: Annotated frame with timestamp uploaded
6. **Submit**: Form submitted automatically
7. **Cooldown**: Same vehicle won't trigger another report for 5 minutes

```
Vehicle PARKED over driveway
    ↓
Extract: LPR + Make/Model + Scene
    ↓
Check Cooldown (5 min per vehicle)
    ↓
Background Thread → Playwright
    ↓
Fill Form + Upload Image
    ↓
Submit to SF311
    ↓
✅ Report Submitted
```

## Setup

### 1. Install Playwright Browsers

Playwright requires browser binaries to be installed:

```bash
# Install Playwright browsers (one-time setup)
playwright install chromium

# Or install all browsers
playwright install
```

### 2. Configure Environment Variables

Edit `.env` file:

```bash
# SF311 Configuration
SF311_ENABLED="true"  # Enable automated submissions
SF311_ADDRESS="123 Example St"  # Your street address
SF311_CROSS_STREET="2nd St"  # Optional
SF311_NEIGHBORHOOD="South Beach"  # Optional
SF311_CONTACT_NAME="Your Name"  # Optional
SF311_CONTACT_EMAIL="you@example.com"  # Optional
SF311_HEADLESS="true"  # Run browser hidden
```

**Required:**
- `SF311_ENABLED`: Must be "true" to enable
- `SF311_ADDRESS`: Your street address (critical!)

**Optional:**
- `SF311_CROSS_STREET`: Nearest cross street
- `SF311_NEIGHBORHOOD`: San Francisco neighborhood name
- `SF311_CONTACT_NAME`: Your name for the report
- `SF311_CONTACT_EMAIL`: Your email for updates
- `SF311_HEADLESS`: "false" to see browser (debugging)

### 3. Test Configuration

Test the SF311 submitter with a sample image:

```bash
# Use the standalone script to test
python submit_311.py \
  --address "123 Example St" \
  --cross "2nd St" \
  --neighborhood "South Beach" \
  --image "path/to/test_image.jpg" \
  --plate "ABC123" \
  --vehicle "White Toyota Camry" \
  --blocking-type "Driveway" \
  --name "Your Name" \
  --email "you@example.com"
```

This will open a browser and fill out the form with your data. Keep `SF311_HEADLESS="false"` during testing so you can see the browser and verify the form is filled correctly.

### 4. Start Pipeline

```bash
# Start with SF311 enabled
./start_web.sh
```

Check logs for SF311 initialization:

```
[SF311] Initialized for address: 123 Example St
```

## Logs

Monitor SF311 activity in the pipeline logs:

```bash
tail -f web_pipeline.log | grep SF311
```

**Log Messages:**

```
[SF311] Initialized for address: 123 Example St
[Parking] 📋 Vehicle #1 is PARKED over driveway - submitting SF311 report
[SF311] 📝 Queued report submission for vehicle #1
[SF311] Opening form: https://sanfrancisco.form.us...
[SF311] Clicking Start button
[SF311] Filled address: 123 Example St
[SF311] Selected blocking type: Driveway
[SF311] Filled description: Vehicle #1 blocking driveway access...
[SF311] Uploaded photo: /tmp/vehicle_1.jpg
[SF311] Clicking Submit button
[SF311] Submission confirmed!
[SF311] ✅ Successfully submitted report for vehicle #1
```

**Error Handling:**

```
[SF311] Could not fill address field
[SF311] Could not select blocking type
[SF311] ⚠️  Failed to submit report for vehicle #1
```

## Troubleshooting

### No Reports Being Submitted

1. **Check if enabled:**
   ```bash
   echo $SF311_ENABLED
   # Should output: true
   ```

2. **Check address configured:**
   ```bash
   grep SF311_ADDRESS .env
   # Should show your address
   ```

3. **Check logs:**
   ```bash
   grep "\[SF311\]" web_pipeline.log
   ```

4. **Verify vehicle over driveway:**
   - SF311 only triggers for vehicles in PARKED state over driveway polygon
   - Check polygon definition in `app/polygon.py`

### Browser Issues

**Error: Playwright not installed**

```bash
playwright install chromium
```

**Error: Browser crashes in headless mode**

Set `SF311_HEADLESS="false"` in `.env` for debugging:

```bash
SF311_HEADLESS="false"
```

This lets you see what the browser is doing.

### Form Not Submitting

**SF311 form changed:**

The SF311 form UI changes occasionally. The code uses resilient selectors (label-based, not CSS), but you may need to adjust:

1. Set `SF311_HEADLESS="false"` to watch the browser
2. See which field is failing in logs
3. Update `app/sf311_submitter.py` if needed

**Form validation errors:**

- Ensure address is valid San Francisco address
- Ensure cross street is nearby
- Try without optional fields first

### Cooldown Preventing Submission

SF311 has 5-minute cooldown per vehicle (same as email). If a vehicle was reported recently:

```
[SF311] Skipping report for vehicle #1 (cooldown)
```

This is normal to prevent spam. Wait 5 minutes for next report.

## Testing Without Real Submissions

### Test Mode (Dry Run)

To test form filling without actual submission, modify `app/sf311_submitter.py`:

1. Set `SF311_HEADLESS="false"` in `.env`
2. Comment out the submit button click in `_submit_form()`:

```python
# submit_btn.click()  # Comment this line
```

3. Manually review filled form in browser
4. Close browser without submitting

### Manual Testing Script

Use the standalone `submit_311.py` script for testing without running the full pipeline:

```bash
# Test with sample data
python submit_311.py \
  --address "123 Main St" \
  --image "test_frame.jpg" \
  --plate "TEST123" \
  --vehicle "Test Vehicle" \
  --blocking-type "Driveway"
```

The browser will stop at the review page, letting you verify before submitting.

## Integration Architecture

```python
# app/sf311_submitter.py
class SF311Submitter:
    def submit_report(track_id, bbox, frame, make_model, license_plate, scene_description)
        # Runs in background thread
        # Cooldown check (5 min)
        # Save annotated frame
        # Open browser (Playwright)
        # Fill form with data
        # Upload photo
        # Submit
        # Update cooldown timestamp

# app/parking_detector.py
if is_over_driveway(bbox):
    if sf311_submitter:
        sf311_submitter.submit_report(...)

# gstreamer_web_pipeline.py
sf311_submitter = SF311Submitter(
    address=os.getenv('SF311_ADDRESS'),
    ...
)
parking_detector = ParkingDetector(
    sf311_submitter=sf311_submitter,
    ...
)
```

## Configuration Examples

### Minimal (Address Only)

```bash
SF311_ENABLED="true"
SF311_ADDRESS="123 Example St"
SF311_HEADLESS="true"
```

### Full Configuration

```bash
SF311_ENABLED="true"
SF311_ADDRESS="123 Example St"
SF311_CROSS_STREET="2nd St"
SF311_NEIGHBORHOOD="South Beach"
SF311_CONTACT_NAME="John Doe"
SF311_CONTACT_EMAIL="john@example.com"
SF311_HEADLESS="true"
```

### Debugging Configuration

```bash
SF311_ENABLED="true"
SF311_ADDRESS="123 Example St"
SF311_HEADLESS="false"  # Watch browser
```

## Security Notes

- ✅ No credentials stored (SF311 doesn't require login)
- ✅ Form data is public information (license plates visible on street)
- ✅ Browser runs locally on your machine
- ✅ Annotated frames never leave your network (except uploaded to SF311)
- ⚠️  Don't commit `.env` to git (already in `.gitignore`)

## Performance Impact

- **Background Threading**: Form submission runs in separate thread, doesn't block detection
- **Cooldown**: 5-minute limit prevents excessive submissions
- **Headless Mode**: Uses less resources than visible browser
- **Browser Lifecycle**: Browser opens/closes per submission (not persistent)

**Typical submission time:** 10-20 seconds per report

## Advanced Configuration

### Adjust Cooldown Period

Edit `gstreamer_web_pipeline.py`:

```python
sf311_submitter = SF311Submitter(
    cooldown_seconds=600.0,  # 10 minutes instead of 5
    ...
)
```

### Customize Form Fields

Edit `app/sf311_submitter.py` → `_build_description()` to customize report text.

### Debug Form Selectors

Set `SF311_HEADLESS="false"` and add print statements in `app/sf311_submitter.py`:

```python
def _fill_address_fields(self, page):
    print(f"[DEBUG] Filling address: {self.address}")
    page.get_by_label("Address", exact=False).fill(self.address)
    print("[DEBUG] Address filled successfully")
```

## Comparison: Old vs New Implementation

### Old Code (Buggy)

```python
# submit_311.py - Line 27
submit_311_report(
    address="123 Example St",  # ❌ HARDCODED!
    street_address=args.address,  # Ignored
    ...
)
```

**Problems:**
- Hardcoded address
- CLI arguments ignored
- No integration with detection
- Manual execution only

### New Code (Fixed)

```python
# app/sf311_submitter.py
class SF311Submitter:
    def __init__(self, address, ...):
        self.address = address  # ✅ From environment

    def submit_report(self, track_id, bbox, frame, ...):
        # ✅ Fully automated
        # ✅ Integrated with parking detection
        # ✅ Background threading
        # ✅ Cooldown management
```

**Improvements:**
- ✅ Environment-based configuration
- ✅ Automated integration
- ✅ Non-blocking background execution
- ✅ Smart cooldown per vehicle
- ✅ Rich data (LPR + make/model)

## FAQ

**Q: Will this flood SF311 with reports?**

A: No. The 5-minute cooldown per vehicle prevents spam. Each unique vehicle can only trigger one report every 5 minutes.

**Q: What if the same car parks multiple times per day?**

A: Each time it parks, a new report is submitted (if 5 minutes passed since last report).

**Q: Can I disable SF311 but keep email notifications?**

A: Yes. Set `SF311_ENABLED="false"` in `.env`. Email and SF311 are independent.

**Q: Does this work with other cities besides San Francisco?**

A: No, this is specifically for SF311 (sanfrancisco.form.us). Other cities have different systems.

**Q: Can I test without actually submitting?**

A: Yes. Set `SF311_HEADLESS="false"` and manually close browser before clicking Submit.

**Q: What data is included in the report?**

A: Vehicle ID, timestamp, license plate (if detected), make/model (if detected), scene description, bounding box coordinates, and annotated photo.

## Support

For issues:
1. Check logs: `grep "\[SF311\]" web_pipeline.log`
2. Test manually: `python submit_311.py --address "Your Address" --image "test.jpg"`
3. Enable visible browser: `SF311_HEADLESS="false"`
4. Report bugs with log excerpts

## Disable SF311

To disable automated SF311 submissions:

```bash
# Edit .env
SF311_ENABLED="false"
```

Or remove SF311 variables entirely from `.env`.
