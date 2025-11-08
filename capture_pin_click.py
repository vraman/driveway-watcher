#!/usr/bin/env python3
"""Capture the coordinates of the blue pin click for SF311 automation."""
from playwright.sync_api import sync_playwright
import time

FORM_URL = (
    "https://sanfrancisco.form.us.empro.verintcloudservices.com/"
    "form/auto/cs_block_street_sidewalk?Issue=general_enforcement"
)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)
    context = browser.new_context()
    page = context.new_page()

    print("[Capture] Opening form...")
    page.goto(FORM_URL, timeout=30000, wait_until="networkidle")
    page.wait_for_timeout(2000)

    # Click initial Next
    try:
        page.get_by_role("button", name="Next", exact=False).click()
        print("[Capture] Clicked initial Next")
        page.wait_for_timeout(2000)
    except Exception:
        print("[Capture] No initial Next button")

    # Fill address search
    try:
        address_input = page.get_by_placeholder("Find address or place", exact=False)
        address_input.fill("123 Example St")
        print("[Capture] Filled address")
        page.wait_for_timeout(2000)

        address_input.press("Enter")
        print("[Capture] Pressed Enter")
        page.wait_for_timeout(4000)
    except Exception as e:
        print(f"[Capture] Error filling address: {e}")

    # Add JavaScript to capture click coordinates
    page.evaluate("""
        window.clickData = null;
        document.addEventListener('click', function(e) {
            // Find the map element - use the actual map container ID
            const mapElement = document.querySelector('#dform_widget_le_gis_citizen');
            if (mapElement) {
                const rect = mapElement.getBoundingClientRect();
                window.clickData = {
                    pageX: e.pageX,
                    pageY: e.pageY,
                    clientX: e.clientX,
                    clientY: e.clientY,
                    mapRelativeX: e.clientX - rect.left,
                    mapRelativeY: e.clientY - rect.top,
                    mapLeft: rect.left,
                    mapTop: rect.top,
                    mapWidth: rect.width,
                    mapHeight: rect.height,
                    mapCenterX: rect.width / 2,
                    mapCenterY: rect.height / 2,
                    offsetFromCenterX: (e.clientX - rect.left) - (rect.width / 2),
                    offsetFromCenterY: (e.clientY - rect.top) - (rect.height / 2),
                    target: e.target.tagName + (e.target.className ? '.' + e.target.className : ''),
                    mapElementId: mapElement.id,
                    mapElementClass: mapElement.className
                };
                console.log('Click captured:', window.clickData);
            } else {
                console.log('ERROR: Map element not found!');
            }
        });
    """)

    print("\n" + "="*60)
    print("PLEASE MANUALLY CLICK ON THE BLUE PIN NOW")
    print("="*60)
    print("\nWaiting 30 seconds for you to click the pin...")

    # Wait for user to click
    page.wait_for_timeout(30000)

    # Retrieve the click data
    click_data = page.evaluate("window.clickData")

    if click_data:
        print("\n" + "="*60)
        print("CLICK DATA CAPTURED:")
        print("="*60)
        print(f"Target element: {click_data['target']}")
        print(f"Map element: id='{click_data['mapElementId']}' class='{click_data['mapElementClass']}'")
        print(f"\nMap position: Left={click_data['mapLeft']:.0f}, Top={click_data['mapTop']:.0f}")
        print(f"Map size: {click_data['mapWidth']:.0f} x {click_data['mapHeight']:.0f}")
        print(f"Map center: ({click_data['mapCenterX']:.0f}, {click_data['mapCenterY']:.0f})")
        print(f"\nClick (viewport): X={click_data['clientX']}, Y={click_data['clientY']}")
        print(f"Click (map-relative): X={click_data['mapRelativeX']:.1f}, Y={click_data['mapRelativeY']:.1f}")
        print(f"Offset from map center: X={click_data['offsetFromCenterX']:.1f}, Y={click_data['offsetFromCenterY']:.1f}")
        print("="*60)

        # Save to file
        with open("/tmp/pin_click_coords.txt", "w") as f:
            f.write(f"# Map-relative coordinates\n")
            f.write(f"map_relative_x={click_data['mapRelativeX']}\n")
            f.write(f"map_relative_y={click_data['mapRelativeY']}\n")
            f.write(f"# Offset from map center (USE THIS)\n")
            f.write(f"offset_from_center_x={click_data['offsetFromCenterX']}\n")
            f.write(f"offset_from_center_y={click_data['offsetFromCenterY']}\n")
            f.write(f"# Map info\n")
            f.write(f"map_width={click_data['mapWidth']}\n")
            f.write(f"map_height={click_data['mapHeight']}\n")
            f.write(f"map_element_id={click_data['mapElementId']}\n")
        print("\nCoordinates saved to /tmp/pin_click_coords.txt")
    else:
        print("\nNo click detected!")

    # Keep browser open to verify
    print("\nKeeping browser open for 10 more seconds to verify...")
    page.wait_for_timeout(10000)

    browser.close()
    print("\nDone!")
