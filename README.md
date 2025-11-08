## SF311 form automation (Playwright)

This project can automatically open the SF 311 "Blocked street/sidewalk (general enforcement)" form and prefill details detected by the vision pipeline.

Target form: `https://sanfrancisco.form.us.empro.verintcloudservices.com/form/auto/cs_block_street_sidewalk?Issue=general_enforcement`

### Install

1) Install dependencies (uv or pip):

```bash
uv sync
# or
pip install -e .
```

2) Install Playwright browsers:

```bash
python -m playwright install --with-deps
```

### Usage

Run detection to collect an annotated frame and vehicle details, then run the submitter. Or provide fields manually.

```bash
python submit_311.py \
  --address "123 Example St, San Francisco, CA" \
  --cross "Near 2nd Ave" \
  --neighborhood "Inner Sunset" \
  --image annotated_frame.jpg \
  --plate "8ABC123" \
  --vehicle "Toyota Camry (2018)" \
  --blocking-type "Driveway" \
  --name "Your Name" \
  --email "you@example.com"
```

Notes:
- The script opens a visible browser and advances through the form using label-based locators. It may pause on the review screen for you to confirm and submit.
- Some flows display a temporary password creation screen. The script handles this by creating a compliant session password automatically.
- If a particular field label changes, adjust the locators in `app/form_fill.py` accordingly.


