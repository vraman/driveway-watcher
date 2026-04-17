# SF311 Deep Dive

Supplement to the [main README](../README.md#sf311-form-automation). See README for setup and env vars.

## Log Messages

Monitor SF311 activity:

```bash
tail -f web_pipeline.log | grep SF311
```

Successful submission:

```
[SF311] Initialized for address: 123 Example St
[Parking] Vehicle #1 is PARKED over driveway - submitting SF311 report
[SF311] Queued report submission for vehicle #1
[SF311] Opening form: https://sanfrancisco.form.us...
[SF311] Clicking Start button
[SF311] Filled address: 123 Example St
[SF311] Selected blocking type: Driveway
[SF311] Uploaded photo: /tmp/vehicle_1.jpg
[SF311] Clicking Submit button
[SF311] Successfully submitted report for vehicle #1
```

Errors:

```
[SF311] Could not fill address field
[SF311] Could not select blocking type
[SF311] Failed to submit report for vehicle #1
[SF311] Skipping report for vehicle #1 (cooldown)
```

## Debugging Form Selectors

SF311 occasionally changes their form UI. The code uses label-based selectors (not CSS) for resilience, but you may still need to adjust.

1. Set `SF311_HEADLESS=false` in `.env`
2. Watch the browser — note which field fails
3. Update selectors in `app/sf311_submitter.py`

To add debug logging:

```python
def _fill_address_fields(self, page):
    print(f"[DEBUG] Filling address: {self.address}")
    page.get_by_label("Address", exact=False).fill(self.address)
    print("[DEBUG] Address filled successfully")
```

## Adjusting Cooldown

Default is 5 minutes per vehicle. To change, edit `gstreamer_web_pipeline.py`:

```python
sf311_submitter = SF311Submitter(
    cooldown_seconds=600.0,  # 10 minutes
    ...
)
```

## Performance

- Runs in a background thread — doesn't block detection
- Browser opens/closes per submission (not persistent)
- Typical submission: 10-20 seconds

## FAQ

**Will this flood SF311 with reports?**
No. 5-minute cooldown per vehicle prevents spam.

**What if the same car parks multiple times per day?**
Each new parking event triggers a report (after cooldown expires).

**Can I disable SF311 but keep email?**
Yes. Set `SF311_ENABLED=false`. They're independent.

**Does this work outside San Francisco?**
No. It's specific to the SF311 Verint form. Other cities use different systems.

**What data is included?**
Vehicle ID, timestamp, license plate, make/model, scene description, and annotated photo.
