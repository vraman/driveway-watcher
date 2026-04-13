#!/usr/bin/env python3
"""
Generate PWA icons for Driveway Vision app.

Creates icons in various sizes with a gradient background and camera/car emoji.
"""
import cv2
import numpy as np
from pathlib import Path

# Icon sizes to generate
ICON_SIZES = [72, 96, 128, 144, 152, 192, 384, 512]

# Color scheme (matching the app theme)
GRADIENT_START = (0x66, 0x7e, 0xea)  # RGB: #667eea
GRADIENT_END = (0x76, 0x4b, 0xa2)    # RGB: #764ba2


def create_gradient_background(size: int) -> np.ndarray:
    """Create a diagonal gradient background."""
    img = np.zeros((size, size, 3), dtype=np.uint8)

    for y in range(size):
        for x in range(size):
            # Diagonal gradient from top-left to bottom-right
            ratio = (x + y) / (2 * size)

            # Interpolate between start and end colors
            b = int(GRADIENT_START[0] * (1 - ratio) + GRADIENT_END[0] * ratio)
            g = int(GRADIENT_START[1] * (1 - ratio) + GRADIENT_END[1] * ratio)
            r = int(GRADIENT_START[2] * (1 - ratio) + GRADIENT_END[2] * ratio)

            img[y, x] = (b, g, r)

    return img


def add_rounded_square(img: np.ndarray, padding_ratio: float = 0.15) -> np.ndarray:
    """Add a rounded white square overlay."""
    size = img.shape[0]
    padding = int(size * padding_ratio)
    corner_radius = int(size * 0.1)

    # Create white rounded rectangle
    overlay = img.copy()
    x1, y1 = padding, padding
    x2, y2 = size - padding, size - padding

    cv2.rectangle(overlay, (x1 + corner_radius, y1), (x2 - corner_radius, y2), (255, 255, 255), -1)
    cv2.rectangle(overlay, (x1, y1 + corner_radius), (x2, y2 - corner_radius), (255, 255, 255), -1)

    # Add rounded corners
    cv2.circle(overlay, (x1 + corner_radius, y1 + corner_radius), corner_radius, (255, 255, 255), -1)
    cv2.circle(overlay, (x2 - corner_radius, y1 + corner_radius), corner_radius, (255, 255, 255), -1)
    cv2.circle(overlay, (x1 + corner_radius, y2 - corner_radius), corner_radius, (255, 255, 255), -1)
    cv2.circle(overlay, (x2 - corner_radius, y2 - corner_radius), corner_radius, (255, 255, 255), -1)

    # Blend with original
    alpha = 0.2
    img = cv2.addWeighted(img, 1 - alpha, overlay, alpha, 0)

    return img


def add_car_icon(img: np.ndarray) -> np.ndarray:
    """Add a simple car icon using shapes."""
    size = img.shape[0]
    center_x, center_y = size // 2, size // 2

    # Car body dimensions
    car_width = int(size * 0.4)
    car_height = int(size * 0.2)
    car_top_width = int(size * 0.25)
    car_top_height = int(size * 0.12)

    # Car color (white)
    car_color = (255, 255, 255)
    line_thickness = max(2, size // 64)

    # Draw car body (rectangle)
    body_x1 = center_x - car_width // 2
    body_y1 = center_y
    body_x2 = center_x + car_width // 2
    body_y2 = center_y + car_height

    cv2.rectangle(img, (body_x1, body_y1), (body_x2, body_y2), car_color, -1)

    # Draw car top (cabin)
    top_x1 = center_x - car_top_width // 2
    top_y1 = center_y - car_top_height
    top_x2 = center_x + car_top_width // 2
    top_y2 = center_y

    cv2.rectangle(img, (top_x1, top_y1), (top_x2, top_y2), car_color, -1)

    # Draw wheels
    wheel_radius = int(size * 0.05)
    wheel_y = body_y2 - wheel_radius // 2
    left_wheel_x = body_x1 + int(car_width * 0.25)
    right_wheel_x = body_x2 - int(car_width * 0.25)

    cv2.circle(img, (left_wheel_x, wheel_y), wheel_radius, (50, 50, 50), -1)
    cv2.circle(img, (right_wheel_x, wheel_y), wheel_radius, (50, 50, 50), -1)

    # Add camera icon above car
    camera_y = top_y1 - int(size * 0.1)
    camera_size = int(size * 0.08)

    # Camera body
    cv2.rectangle(
        img,
        (center_x - camera_size // 2, camera_y - camera_size // 2),
        (center_x + camera_size // 2, camera_y + camera_size // 2),
        car_color,
        -1
    )

    # Camera lens
    lens_radius = camera_size // 3
    cv2.circle(img, (center_x, camera_y), lens_radius, (102, 126, 234), -1)

    return img


def add_text(img: np.ndarray, text: str = "DV") -> np.ndarray:
    """Add text overlay."""
    size = img.shape[0]
    font = cv2.FONT_HERSHEY_BOLD
    font_scale = size / 200
    thickness = max(2, size // 64)
    color = (255, 255, 255)

    # Get text size
    (text_width, text_height), baseline = cv2.getTextSize(text, font, font_scale, thickness)

    # Position at bottom
    x = (size - text_width) // 2
    y = size - int(size * 0.15)

    cv2.putText(img, text, (x, y), font, font_scale, color, thickness, cv2.LINE_AA)

    return img


def generate_icon(size: int, output_path: Path) -> None:
    """Generate a single icon at the specified size."""
    print(f"Generating {size}x{size} icon...")

    # Create gradient background
    img = create_gradient_background(size)

    # Add rounded square overlay
    img = add_rounded_square(img)

    # Add car and camera icon
    img = add_car_icon(img)

    # Save
    cv2.imwrite(str(output_path), img)
    print(f"  Saved: {output_path}")


def main():
    """Generate all PWA icons."""
    # Create output directory
    output_dir = Path("static/icons")
    output_dir.mkdir(parents=True, exist_ok=True)

    print("Generating PWA icons for Driveway Vision...")
    print(f"Output directory: {output_dir}")
    print()

    # Generate each icon size
    for size in ICON_SIZES:
        output_path = output_dir / f"icon-{size}.png"
        generate_icon(size, output_path)

    print()
    print("All icons generated successfully!")
    print()
    print("Generated icons:")
    for size in ICON_SIZES:
        print(f"  - icon-{size}.png ({size}x{size})")


if __name__ == "__main__":
    main()
