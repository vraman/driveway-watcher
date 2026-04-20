"""
SF311 automated report submission for blocked driveway violations.

Integrates with parking detection to automatically submit reports when
vehicles park over the driveway polygon.
"""
import logging
import os
import time
import tempfile
import threading
from typing import Optional, Any
from pathlib import Path
from datetime import datetime
import cv2

from playwright.sync_api import sync_playwright, Page, TimeoutError as PlaywrightTimeout

logger = logging.getLogger(__name__)


FORM_URL = (
    "https://sanfrancisco.form.us.empro.verintcloudservices.com/"
    "form/auto/cs_block_street_sidewalk?Issue=general_enforcement"
)


class SF311Submitter:
    """Automates SF311 blocked driveway report submissions."""

    def __init__(
        self,
        address: str,
        cross_street: Optional[str] = None,
        neighborhood: Optional[str] = None,
        contact_name: Optional[str] = None,
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
        cooldown_seconds: float = 300.0,  # 5 minutes
        headless: bool = True,
        session_password: str = "driveway-watcher",  # arbitrary string for Verint form draft saving
    ):
        """
        Initialize SF311 submitter.

        Args:
            address: Street address of your driveway
            cross_street: Cross street (optional)
            neighborhood: Neighborhood name (optional)
            contact_name: Your full name for reports (optional)
            contact_email: Your email for reports (optional)
            contact_phone: Your phone number for reports (optional)
            cooldown_seconds: Minimum time between reports for same vehicle
            headless: Run browser in headless mode
            session_password: Password for Verint form session saving
        """
        self.address = address
        self.cross_street = cross_street
        self.neighborhood = neighborhood
        self.contact_name = contact_name
        self.contact_email = contact_email
        self.contact_phone = contact_phone
        self.cooldown_seconds = cooldown_seconds
        self.headless = headless
        self.session_password = session_password

        # Track last submission time per track_id
        self.last_submission: dict[int, float] = {}

        # Validate configuration
        if not self.address:
            logger.warning("[SF311] WARNING: Address not configured. SF311 submissions disabled.")
            self.enabled = False
        else:
            self.enabled = True
            logger.info(f"[SF311] Initialized for address: {self.address}")

    def should_submit(self, track_id: int) -> bool:
        """
        Check if enough time has passed since last submission for this vehicle.

        Args:
            track_id: Vehicle track ID

        Returns:
            True if submission should be attempted
        """
        if not self.enabled:
            return False

        now = time.time()
        last_time = self.last_submission.get(track_id, 0)

        if now - last_time >= self.cooldown_seconds:
            return True

        return False

    def file_report(
        self,
        vehicle_description: str,
        license_plate: Optional[str] = None,
        additional_details: Optional[str] = None,
        image_base64: Optional[str] = None,
    ) -> tuple[bool, dict]:
        """
        File SF311 report from manual approval (PWA workflow).

        Args:
            vehicle_description: Vehicle make/model description
            license_plate: License plate text
            additional_details: Scene description or additional details
            image_base64: Base64-encoded JPEG image (raw, without annotations)

        Returns:
            (success, result_dict) - success boolean and result details
        """
        if not self.enabled:
            return (False, {"error": "SF311 submitter not enabled"})

        logger.info(f"[SF311] Filing report for {vehicle_description} ({license_plate})")

        # Decode base64 image to frame if provided
        frame = None
        if image_base64:
            try:
                import base64
                import numpy as np
                # Remove data URL prefix if present
                if ',' in image_base64:
                    image_base64 = image_base64.split(',')[1]

                # Decode base64 to bytes
                img_bytes = base64.b64decode(image_base64)
                # Convert to numpy array
                nparr = np.frombuffer(img_bytes, np.uint8)
                # Decode to OpenCV image
                frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                logger.info(f"[SF311] Decoded image from base64: {frame.shape if frame is not None else 'failed'}")
            except Exception as e:
                logger.error(f"[SF311] Failed to decode image: {e}")
                frame = None

        # Run submission in background thread
        result_container = {"success": False, "result": {}}

        def submission_thread():
            try:
                # Save image to temp file
                image_path = None
                if frame is not None:
                    with tempfile.NamedTemporaryFile(suffix='_approval.jpg', delete=False) as tmp_file:
                        tmp_path = tmp_file.name
                        cv2.imwrite(tmp_path, frame)
                        image_path = tmp_path
                        logger.info(f"[SF311] Saved image to: {image_path}")

                # Submit the report
                success = self._do_submission(
                    track_id=0,  # No track_id for manual approvals
                    bbox=(0, 0, 0, 0),  # No bbox for manual approvals
                    image_path=image_path,
                    make_model=vehicle_description,
                    license_plate=license_plate,
                    scene_description=additional_details,
                )

                result_container["success"] = success
                if success:
                    result_container["result"] = {"message": "SF311 report filed successfully"}
                else:
                    result_container["result"] = {"error": "Failed to file SF311 report"}

                # Cleanup temp file
                if image_path and os.path.exists(image_path):
                    try:
                        os.unlink(image_path)
                    except Exception:
                        pass

            except Exception as e:
                logger.error(f"[SF311] Error in submission thread: {e}")
                result_container["success"] = False
                result_container["result"] = {"error": str(e)}

        # Run in thread and wait for completion (approval workflow is not time-critical)
        thread = threading.Thread(target=submission_thread, daemon=False)
        thread.start()
        thread.join(timeout=120)  # Wait up to 2 minutes

        return (result_container["success"], result_container["result"])

    def submit_report(
        self,
        track_id: int,
        bbox: tuple,
        frame: Optional[Any] = None,
        make_model: Optional[str] = None,
        license_plate: Optional[str] = None,
        scene_description: Optional[str] = None,
    ) -> bool:
        """
        Submit SF311 report for blocked driveway.

        Runs in a background thread to avoid blocking the main pipeline.

        Args:
            track_id: Vehicle track ID
            bbox: Bounding box [x1, y1, x2, y2]
            frame: Frame image (numpy array)
            make_model: Vehicle make/model
            license_plate: License plate text
            scene_description: AI-generated scene description

        Returns:
            True if submission was queued
        """
        if not self.should_submit(track_id):
            logger.info(f"[SF311] Skipping report for vehicle #{track_id} (cooldown)")
            return False

        # Run submission in background thread
        thread = threading.Thread(
            target=self._submit_report_threaded,
            args=(track_id, bbox, frame, make_model, license_plate, scene_description),
            daemon=True,
        )
        thread.start()
        logger.info(f"[SF311] 📝 Queued report submission for vehicle #{track_id}")
        return True

    def _submit_report_threaded(
        self,
        track_id: int,
        bbox: tuple,
        frame: Optional[Any],
        make_model: Optional[str],
        license_plate: Optional[str],
        scene_description: Optional[str],
    ):
        """
        Internal method that runs in a background thread.
        """
        try:
            # Save annotated frame to temporary file
            image_path = None
            if frame is not None:
                image_path = self._save_annotated_frame(track_id, bbox, frame)

            # Submit the report
            success = self._do_submission(
                track_id=track_id,
                bbox=bbox,
                image_path=image_path,
                make_model=make_model,
                license_plate=license_plate,
                scene_description=scene_description,
            )

            if success:
                # Update last submission time
                self.last_submission[track_id] = time.time()
                logger.info(f"[SF311] ✅ Successfully submitted report for vehicle #{track_id}")
            else:
                logger.error(f"[SF311] ⚠️  Failed to submit report for vehicle #{track_id}")

            # Cleanup temp file
            if image_path and os.path.exists(image_path):
                try:
                    os.unlink(image_path)
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"[SF311] Error submitting report for vehicle #{track_id}: {e}")

    def _save_annotated_frame(
        self, track_id: int, bbox: tuple, frame: Any
    ) -> str:
        """
        Save annotated frame to temporary file for upload.

        Args:
            track_id: Vehicle track ID
            bbox: Bounding box
            frame: Frame image

        Returns:
            Path to temporary image file
        """
        try:
            x1, y1, x2, y2 = map(int, bbox)

            # Annotate frame
            frame_copy = frame.copy()
            cv2.rectangle(frame_copy, (x1, y1), (x2, y2), (0, 0, 255), 3)
            cv2.putText(
                frame_copy,
                f"Vehicle #{track_id} - PARKED",
                (x1, y1 - 10),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.9,
                (0, 0, 255),
                2,
            )

            # Add timestamp
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cv2.putText(
                frame_copy,
                timestamp,
                (10, 30),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8,
                (255, 255, 255),
                2,
            )

            # Save to temp file
            with tempfile.NamedTemporaryFile(
                suffix=f"_vehicle_{track_id}.jpg", delete=False
            ) as tmp_file:
                tmp_path = tmp_file.name
                cv2.imwrite(tmp_path, frame_copy)
                return tmp_path

        except Exception as e:
            logger.error(f"[SF311] Failed to save annotated frame: {e}")
            return None

    def _do_submission(
        self,
        track_id: int,
        bbox: tuple,
        image_path: Optional[str],
        make_model: Optional[str],
        license_plate: Optional[str],
        scene_description: Optional[str],
    ) -> bool:
        """
        Perform the actual form submission using Playwright.

        Uses best-effort pattern: if a field doesn't exist, continue anyway.

        Returns:
            True if submission completed successfully
        """
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=self.headless)
                context = browser.new_context()
                page = context.new_page()
                page.set_default_timeout(10000)

                logger.info(f"[SF311] Opening form: {FORM_URL}")
                page.goto(FORM_URL, timeout=30000, wait_until="networkidle")
                page.wait_for_timeout(500)  # Wait for page to fully render
                logger.info("[SF311] Page loaded")

                # Handle initial screens
                self._maybe_click_start(page)
                self._maybe_click_initial_next(page)
                self._maybe_handle_password_gate(page)

                # Fill address fields
                self._fill_address_fields(page)

                # Fill vehicle details page (Nature of Request, Make, Model, etc.)
                description = self._build_description(
                    track_id, bbox, make_model, license_plate, scene_description
                )
                self._fill_vehicle_details(page, make_model, license_plate, image_path, description)

                # Fill contact info
                self._fill_contact_info(page)

                # # Navigate through form pages
                # self._navigate_to_submit(page)

                # Final submit
                submitted = self._submit_form(page)

                browser.close()
                return submitted

        except Exception as e:
            logger.error(f"[SF311] Submission error: {e}")
            return False

    def _maybe_click_start(self, page: Page) -> None:
        """Click Start button if present."""
        try:
            start_button = page.get_by_role("button", name="Start")
            if start_button.is_visible(timeout=2000):
                logger.info("[SF311] Clicking Start button")
                start_button.click()
                return
        except Exception:
            pass

        try:
            start_link = page.get_by_role("link", name="Start")
            if start_link.is_visible(timeout=2000):
                logger.info("[SF311] Clicking Start link")
                start_link.click()
        except Exception:
            pass

    def _maybe_click_initial_next(self, page: Page) -> None:
        """Click initial Next/Continue if present."""
        # Try multiple times with different approaches
        for attempt in range(3):
            for label in ("Next", "Continue"):
                try:
                    btn = page.get_by_role("button", name=label, exact=False)
                    if btn.is_visible(timeout=3000):
                        logger.info(f"[SF311] Clicking {label} button (attempt {attempt + 1})")
                        btn.click()
                        page.wait_for_timeout(500)  # Wait for page to load
                        return
                except Exception as e:
                    if attempt == 2:  # Log on last attempt
                        logger.info(f"[SF311] Could not find {label} button: {e}")
                    continue

            # Wait a bit before retrying
            page.wait_for_timeout(1000)

    def _maybe_handle_password_gate(self, page: Page) -> None:
        """Handle Verint password prompt if present."""
        try:
            if page.get_by_text("Please enter a password", exact=False).first.is_visible(
                timeout=2000
            ):
                logger.info("[SF311] Handling password prompt")
                page.get_by_label("Password", exact=False).fill(self.session_password)
                page.get_by_label("Confirm password", exact=False).fill(
                    self.session_password
                )
                page.get_by_role("button", name="Save").click()
                page.wait_for_timeout(1000)
        except Exception:
            pass

    def _fill_address_fields(self, page: Page) -> None:
        """Fill address-related fields (best-effort)."""
        # Address - handle map search box with pin confirmation
        try:
            # Find the map search box by placeholder
            logger.info("[SF311] Looking for map search box...")
            address_input = page.get_by_placeholder("Find address or place", exact=False)

            logger.info(f"[SF311] Typing address into map search: {self.address}")
            address_input.fill(self.address)
            page.wait_for_timeout(500)  # Wait for search results/autocomplete

            # Try pressing Enter to search
            try:
                address_input.press("Enter")
                logger.info("[SF311] Pressed Enter to search")
                page.wait_for_timeout(4000)  # Wait for map to update with pin
            except Exception:
                pass


            # Look for and click the blue map pin to populate Location box
            logger.info("[SF311] Looking for blue pin on map...")
            pin_clicked = False

            # Find the map element and click at the center (where the pin should be after search)
            try:
                logger.info("[SF311] Finding map element and clicking pin...")
                # Use the actual map container: #dform_widget_le_gis_citizen
                map_elem = page.locator("#dform_widget_le_gis_citizen").first
                box = map_elem.bounding_box()

                if box:
                    # After searching for an address, the pin appears at the center of the map
                    # Captured offset from center: X=-0.18, Y=-0.46 (essentially centered)
                    center_x = box['x'] + box['width'] / 2
                    center_y = box['y'] + box['height'] / 2

                    logger.info(f"[SF311] Map at: x={box['x']:.0f}, y={box['y']:.0f}, w={box['width']:.0f}, h={box['height']:.0f}")
                    logger.info(f"[SF311] Clicking at map center: ({center_x:.0f}, {center_y:.0f})")

                    page.mouse.click(center_x, center_y)
                    logger.info("[SF311] Clicked pin at map center")
                    pin_clicked = True
                    page.wait_for_timeout(500)  # Wait for Location box to populate
                else:
                    logger.info("[SF311] Could not get map bounding box")
            except Exception as e:
                logger.info(f"[SF311] Map-relative click failed: {e}")

            # Try Playwright click on SVG image element
            if not pin_clicked:
                try:
                    logger.info("[SF311] Trying Playwright click on SVG image...")
                    svg_images = page.locator("svg image")
                    count = svg_images.count()
                    logger.info(f"[SF311] Found {count} SVG image elements")
                    if count > 0:
                        svg_images.first.click(force=True)  # Force click even if not visible
                        logger.info("[SF311] Clicked first SVG image with force=True")
                        pin_clicked = True
                        page.wait_for_timeout(500)
                except Exception as e:
                    logger.info(f"[SF311] SVG image click failed: {e}")

            # Try XPath approach
            if not pin_clicked:
                try:
                    logger.info("[SF311] Trying XPath for search-pointer...")
                    pin = page.locator("xpath=//*[local-name()='image' and contains(@*[local-name()='href'], 'search-pointer')]").first
                    if pin.is_visible(timeout=2000):
                        pin.click(force=True)
                        logger.info("[SF311] Clicked pin using XPath")
                        pin_clicked = True
                        page.wait_for_timeout(500)
                except Exception as e:
                    logger.info(f"[SF311] XPath approach failed: {e}")

            if not pin_clicked:
                logger.info("[SF311] Could not click map pin, location may not be confirmed")

            # Click Next to proceed after location is confirmed
            try:
                logger.info("[SF311] Looking for Next button after location selection...")
                next_btn = page.get_by_role("button", name="Next", exact=False)
                if next_btn.is_visible(timeout=3000):
                    next_btn.click()
                    logger.info("[SF311] Clicked Next after location")
                    page.wait_for_timeout(500)
            except Exception as e:
                logger.info(f"[SF311] Could not click Next button: {e}")

            logger.info(f"[SF311] Address/location selection completed")
        except Exception as e:
            logger.error(f"[SF311] Error with address search: {e}")

        # Cross street
        if self.cross_street:
            try:
                page.get_by_label("Cross Street", exact=False).fill(self.cross_street)
                logger.info(f"[SF311] Filled cross street: {self.cross_street}")
            except Exception:
                pass

        # Neighborhood
        if self.neighborhood:
            try:
                page.get_by_label("Neighborhood", exact=False).fill(self.neighborhood)
                logger.info(f"[SF311] Filled neighborhood: {self.neighborhood}")
            except Exception:
                pass

    def _fill_vehicle_details(
        self, page: Page, make_model: Optional[str], license_plate: Optional[str], image_path: Optional[str], description: Optional[str]
    ) -> None:
        """Fill vehicle details page (Nature of Request, Make, Model, Type, Color, Plate, Photo)."""

        # Select Nature of Request dropdown: "Blocking My Driveway - Citation Only"
        try:
            logger.info("[SF311] Selecting 'Blocking My Driveway - Citation Only'...")
            page.select_option("select:has-text('Nature of Request'), [name*='nature'], [id*='nature']",
                             label="Blocking My Driveway - Citation Only", timeout=1000)
            logger.info("[SF311] Selected nature of request")
        except Exception:
            try:
                # Try by label
                page.get_by_label("Nature of Request", exact=False).select_option(label="Blocking My Driveway - Citation Only", timeout=1000)
                logger.info("[SF311] Selected nature of request via label")
            except Exception as e:
                logger.info(f"[SF311] Could not select nature of request: {e}")

        # Parse make and model from make_model string (e.g., "White Toyota Camry")
        vehicle_make = "Unknown"
        vehicle_model = "Unknown"
        vehicle_color = "Unknown"

        if make_model:
            parts = make_model.split()
            if len(parts) >= 3:
                vehicle_color = parts[0]
                vehicle_make = parts[1]
                vehicle_model = " ".join(parts[2:])
            elif len(parts) == 2:
                vehicle_make = parts[0]
                vehicle_model = parts[1]
            elif len(parts) == 1:
                vehicle_make = parts[0]

        # Fill Vehicle Make
        try:
            page.get_by_label("Vehicle Make", exact=False).fill(vehicle_make)
            logger.info(f"[SF311] Filled vehicle make: {vehicle_make}")
        except Exception:
            logger.info("[SF311] Could not fill vehicle make")

        # Fill Vehicle Model
        try:
            page.get_by_label("Vehicle Model", exact=False).fill(vehicle_model)
            logger.info(f"[SF311] Filled vehicle model: {vehicle_model}")
        except Exception:
            logger.info("[SF311] Could not fill vehicle model")

        # Select Vehicle Type: "Car (4 door)"
        try:
            page.get_by_label("Vehicle Type", exact=False).select_option(label="Car (4 door)")
            logger.info("[SF311] Selected vehicle type: Car (4 door)")
        except Exception:
            logger.info("[SF311] Could not select vehicle type")

        # Fill Vehicle Color
        try:
            page.get_by_label("Vehicle Color", exact=False).fill(vehicle_color)
            logger.info(f"[SF311] Filled vehicle color: {vehicle_color}")
        except Exception:
            logger.info("[SF311] Could not fill vehicle color")

        # Fill License Plate Number
        if license_plate:
            try:
                page.get_by_label("License Plate", exact=False).fill(license_plate)
                logger.info(f"[SF311] Filled license plate: {license_plate}")
            except Exception:
                logger.info("[SF311] Could not fill license plate")

        # Upload photo
        if image_path and os.path.exists(image_path):
            try:
                # Try by label
                file_input = page.get_by_label("Upload", exact=False)
                if file_input.is_visible(timeout=2000):
                    file_input.set_input_files(image_path)
                    logger.info(f"[SF311] Uploaded photo: {image_path}")
                else:
                    # Try generic file input
                    page.set_input_files("input[type=file]", image_path)
                    logger.info(f"[SF311] Uploaded photo via file input")
            except Exception as e:
                logger.info(f"[SF311] Could not upload photo: {e}")
        
        self._fill_description(page, description)

        # Click Next
        try:
            page.get_by_role("button", name="Next", exact=False).click()
            logger.info("[SF311] Clicked Next after vehicle details")
            page.wait_for_timeout(1000)
        except Exception as e:
            logger.info(f"[SF311] Could not click Next: {e}")


    def _build_description(
        self,
        track_id: int,
        bbox: tuple,
        make_model: Optional[str],
        license_plate: Optional[str],
        scene_description: Optional[str],
    ) -> str:
        """Build report description from available information."""
        parts = [f"Vehicle #{track_id} blocking driveway access."]

        if license_plate:
            parts.append(f"License Plate: {license_plate}")

        if make_model:
            parts.append(f"Vehicle: {make_model}")

        x1, y1, x2, y2 = map(int, bbox)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        parts.append(f"Detected at: {timestamp}")

        if scene_description:
            parts.append(f"Details: {scene_description}")

        return " | ".join(parts)

    def _fill_description(self, page: Page, description: str) -> None:
        """Fill description field (best-effort)."""
        try:
            page.get_by_label("Description", exact=False).fill(description)
            logger.info(f"[SF311] Filled description: {description[:100]}...")
        except Exception:
            try:
                # Try generic textbox
                page.get_by_role("textbox").first.fill(description)
                logger.info("[SF311] Filled description via textbox")
            except Exception:
                logger.info("[SF311] Could not fill description")

    def _upload_photo(self, page: Page, image_path: str) -> None:
        """Upload photo (best-effort)."""
        if not os.path.exists(image_path):
            return

        try:
            # Try by label
            file_input = page.get_by_label("Upload", exact=False)
            if file_input.is_visible(timeout=2000):
                file_input.set_input_files(image_path)
                logger.info(f"[SF311] Uploaded photo: {image_path}")
                return
        except Exception:
            pass

        try:
            # Try generic file input
            page.set_input_files("input[type=file]", image_path)
            logger.info(f"[SF311] Uploaded photo via file input")
        except Exception:
            logger.info("[SF311] Could not upload photo")

    def _fill_contact_info(self, page: Page) -> None:
        """Fill contact information (best-effort)."""
        try:
            self._fill_contact_info_impl(page)
        except Exception as e:
            logger.error(f"[SF311] Error in contact info filling: {e}")
            import traceback
            traceback.print_exc()

    def _fill_contact_info_impl(self, page: Page) -> None:
        """Internal implementation of contact info filling."""
        # Wait for page to be ready
        logger.info("[SF311] Waiting for contact info page to load...")
        page.wait_for_timeout(500)

        # Split full name into first and last name
        first_name = ""
        last_name = ""
        if self.contact_name:
            parts = self.contact_name.split()
            if len(parts) >= 2:
                first_name = parts[0]
                last_name = " ".join(parts[1:])
            elif len(parts) == 1:
                first_name = parts[0]

        # Fill First Name - try input selector directly (more reliable)
        if first_name:
            try:
                # Try input with name/id attribute containing "first"
                page.locator("input[name*='first' i], input[id*='first' i]").first.fill(first_name)
                logger.info(f"[SF311] Filled first name: {first_name}")
            except Exception as e:
                logger.info(f"[SF311] Could not fill first name: {e}")
            page.wait_for_timeout(300)

        # Fill Last Name - try input selector directly
        if last_name:
            try:
                # Try input with name/id attribute containing "last"
                page.locator("input[name*='last' i], input[id*='last' i]").first.fill(last_name)
                logger.info(f"[SF311] Filled last name: {last_name}")
            except Exception as e:
                logger.info(f"[SF311] Could not fill last name: {e}")
            page.wait_for_timeout(300)

        # Fill Phone - try multiple selectors
        logger.info(f"[SF311] Attempting to fill phone field...")
        if self.contact_phone:
            phone_filled = False
            # Strip special characters from phone (keep only digits)
            phone_digits = ''.join(c for c in self.contact_phone if c.isdigit())
            logger.info(f"[SF311] Phone number (digits only): {phone_digits}")

            # Try various selectors for phone
            phone_selectors = [
                ("name=txt_individual_phone_1", lambda: page.locator("input[name='txt_individual_phone_1']")),
                ("id=dform_widget_txt_individual_phone_1", lambda: page.locator("#dform_widget_txt_individual_phone_1")),
                ("name*phone", lambda: page.locator("input[name*='phone' i]").first),
                ("label first", lambda: page.get_by_label("Phone", exact=False).first),
            ]

            for selector_name, selector_func in phone_selectors:
                try:
                    logger.info(f"[SF311] Trying phone selector: {selector_name}")
                    field = selector_func()
                    field.fill(phone_digits)
                    logger.info(f"[SF311] Filled phone using {selector_name}: {phone_digits}")
                    phone_filled = True
                    break
                except Exception as e:
                    logger.info(f"[SF311] Phone selector {selector_name} failed: {e}")
                    continue

            if not phone_filled:
                logger.info(f"[SF311] Could not fill phone field (tried {len(phone_selectors)} selectors)")

        # Fill Email - try multiple selectors
        if self.contact_email:
            email_filled = False
            # Try various selectors for email
            email_selectors = [
                ("name=txt_individual_email_address_1", lambda: page.locator("input[name='txt_individual_email_address_1']")),
                ("id=dform_widget_txt_individual_email_address_1", lambda: page.locator("#dform_widget_txt_individual_email_address_1")),
                ("name*email", lambda: page.locator("input[name*='email' i]").first),
                ("label first", lambda: page.get_by_label("Email", exact=False).first),
            ]

            for selector_name, selector_func in email_selectors:
                try:
                    logger.info(f"[SF311] Trying email selector: {selector_name}")
                    field = selector_func()
                    field.fill(self.contact_email)
                    logger.info(f"[SF311] Filled email using {selector_name}: {self.contact_email}")
                    email_filled = True
                    break
                except Exception as e:
                    logger.info(f"[SF311] Email selector {selector_name} failed: {e}")
                    continue

            if not email_filled:
                logger.info(f"[SF311] Could not fill email field (tried {len(email_selectors)} selectors)")

        # Click Next to proceed
        try:
            page.get_by_role("button", name="Next", exact=False).click()
            logger.info("[SF311] Clicked Next after contact info")
            page.wait_for_timeout(1000)
        except Exception as e:
            logger.info(f"[SF311] Could not click Next after contact info: {e}")

    def _navigate_to_submit(self, page: Page) -> None:
        """Click final Next button after contact info to reach submit page."""
        try:
            btn = page.get_by_role("button", name="Next", exact=False)
            if btn.is_visible(timeout=2000):
                logger.info(f"[SF311] Clicking final Next to reach Submit page")
                btn.click()
                page.wait_for_timeout(3000)  # Wait 3 seconds for submit page to load
        except Exception as e:
            logger.info(f"[SF311] Could not click final Next: {e}")

    def _submit_form(self, page: Page) -> bool:
        """Attempt final form submission."""
        try:
            logger.info("[SF311] Waiting for Submit button to appear...")
            submit_btn = page.get_by_role("button", name="Submit", exact=False)

            # Wait up to 30 seconds for the submit button to become visible
            if submit_btn.is_visible(timeout=30000):
                logger.info("[SF311] Submit button found!")
                logger.info("\n" + "="*70)
                logger.warning("[SF311] ⚠️  MANUAL REVIEW MODE")
                logger.info("[SF311] Form has been filled out and is ready to submit")
                logger.info("[SF311] Browser will stay open for 5 MINUTES for manual review")
                logger.info("[SF311] Please review the form and click Submit manually if correct")
                logger.info("="*70 + "\n")

                # Keep browser open for 5 minutes for manual review
                page.wait_for_timeout(300000)  # 5 minutes = 300000 ms

                # COMMENTED OUT FOR MANUAL SUBMISSION MODE
                # Uncomment the lines below to enable automatic submission:
                # submit_btn.click()
                # page.wait_for_timeout(3000)
                # # Check for success confirmation
                # try:
                #     if page.get_by_text("Thank you", exact=False).is_visible(timeout=5000):
                #         print("[SF311] Submission confirmed!")
                #         return True
                #     if page.get_by_text("submitted", exact=False).is_visible(timeout=5000):
                #         print("[SF311] Submission confirmed!")
                #         return True
                # except Exception:
                #     pass

                logger.info("[SF311] Manual review period ended - closing browser")
                return True
            else:
                logger.info("[SF311] Submit button not visible after 30 seconds")
                return False
        except Exception as e:
            logger.error(f"[SF311] Submit button not found or error: {e}")

        return False

    def cleanup_old_tracks(self, current_track_ids: set):
        """Remove submission history for tracks that no longer exist."""
        to_remove = [
            tid for tid in self.last_submission.keys() if tid not in current_track_ids
        ]
        for tid in to_remove:
            del self.last_submission[tid]
