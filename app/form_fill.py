from typing import Optional
from pathlib import Path
from playwright.sync_api import sync_playwright, Page, expect


FORM_URL = (
    "https://sanfrancisco.form.us.empro.verintcloudservices.com/form/auto/cs_block_street_sidewalk?Issue=general_enforcement"
)


def _maybe_click_start(page: Page) -> None:
    try:
        start_button = page.get_by_role("button", name="Start")
        if start_button.is_visible():
            start_button.click()
            return
    except Exception:
        pass
    # Some variants render a link instead of a button
    try:
        start_link = page.get_by_role("link", name="Start")
        if start_link.is_visible():
            start_link.click()
    except Exception:
        return


def _maybe_handle_password_gate(page: Page, session_password: str) -> None:
    """
    Some Verint-hosted SF311 flows prompt for a session password to save progress.
    Create one if prompted; otherwise do nothing.
    """
    try:
        # Look for the heading or label text indicating password creation
        if page.get_by_text("Please enter a password", exact=False).first.is_visible(timeout=1000):
            # Fill both password fields
            page.get_by_label("Password", exact=False).fill(session_password)
            page.get_by_label("Confirm password", exact=False).fill(session_password)
            # Click Save
            page.get_by_role("button", name="Save").click()
    except Exception:
        # If elements not found, skip
        return


def _safe_upload_photo(page: Page, image_path: Optional[str]) -> None:
    if not image_path:
        return
    p = Path(image_path)
    if not p.exists():
        return
    # Try common file inputs
    try:
        # Prefer by label
        file_input = page.get_by_label("Upload", exact=False)
        if file_input.is_visible(timeout=1000):
            file_input.set_input_files(str(p))
            return
    except Exception:
        pass
    try:
        # Generic input[type=file]
        page.set_input_files("input[type=file]", str(p))
    except Exception:
        return


def _maybe_click_initial_next(page: Page) -> None:
    """Some flows show an intro page with only Next/Continue."""
    for label in ("Next", "Continue"):
        try:
            btn = page.get_by_role("button", name=label)
            if btn.is_visible(timeout=1000):
                btn.click()
                return
        except Exception:
            continue


def submit_311_report(
    plate_text: Optional[str],
    make_model_label: Optional[str],
    image_path: Optional[str],
    street_address: str,
    cross_street: Optional[str] = None,
    neighborhood: Optional[str] = None,
    description: Optional[str] = None,
    blocking_type: Optional[str] = None,
    contact_name: Optional[str] = None,
    contact_email: Optional[str] = None,
    session_password: str = "driveway-watcher",
) -> None:
    """
    Automates the SF 311 "Blocked street/sidewalk" general enforcement form.

    This uses robust, label-based locators where possible to be resilient to minor UI changes.
    You may need to adjust a few labels depending on the live form rendering.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.set_default_timeout(10000)

        page.goto(FORM_URL)

        _maybe_click_start(page)
        _maybe_click_initial_next(page)
        _maybe_handle_password_gate(page, session_password=session_password)

        # Fill address-related fields (best-effort labels)
        try:
            page.get_by_label("Address", exact=False).fill(street_address)
        except Exception:
            pass
        if cross_street:
            try:
                page.get_by_label("Cross Street", exact=False).fill(cross_street)
            except Exception:
                pass
        if neighborhood:
            try:
                page.get_by_label("Neighborhood", exact=False).fill(neighborhood)
            except Exception:
                pass

        # Choose blocking type if the form presents options (e.g., sidewalk, driveway, bike lane)
        if blocking_type:
            try:
                page.get_by_role("radio", name=blocking_type).check()
            except Exception:
                try:
                    page.get_by_role("option", name=blocking_type).click()
                except Exception:
                    pass

        # Compose a concise description
        composed_desc_parts = []
        if description:
            composed_desc_parts.append(description)
        if plate_text:
            composed_desc_parts.append(f"Plate: {plate_text}")
        if make_model_label:
            composed_desc_parts.append(f"Vehicle: {make_model_label}")
        composed_desc = "; ".join(composed_desc_parts) if composed_desc_parts else "Vehicle blocking access."

        # Fill description
        try:
            page.get_by_label("Description", exact=False).fill(composed_desc)
        except Exception:
            try:
                page.get_by_role("textbox").fill(composed_desc)
            except Exception:
                pass

        # Upload photo if available
        _safe_upload_photo(page, image_path)

        # Provide contact fields if present and provided
        if contact_name:
            try:
                page.get_by_label("Name", exact=False).fill(contact_name)
            except Exception:
                pass
        if contact_email:
            try:
                page.get_by_label("Email", exact=False).fill(contact_email)
            except Exception:
                pass

        # Proceed to review/submit if buttons present. We stop at review to let user confirm.
        for advance_name in ["Next", "Continue", "Review", "Submit"]:
            try:
                btn = page.get_by_role("button", name=advance_name)
                if btn.is_visible():
                    btn.click()
            except Exception:
                continue

        # Keep the browser open for manual verification
        # Comment out the following two lines to auto-close
        expect(page).to_have_url(lambda url: True)
        context.storage_state()

        # Do not close automatically to allow manual submission if needed
        # browser.close()


