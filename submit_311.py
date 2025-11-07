import argparse
from pathlib import Path
from app.form_fill import submit_311_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Submit SF311 blocked street/sidewalk report")
    parser.add_argument("--address", required=True, help="Street address of the issue")
    parser.add_argument("--cross", help="Cross street (optional)")
    parser.add_argument("--neighborhood", help="Neighborhood (optional)")
    parser.add_argument("--image", help="Path to supporting photo (optional)")
    parser.add_argument("--plate", help="License plate text (optional)")
    parser.add_argument("--vehicle", help="Vehicle make/model text (optional)")
    parser.add_argument(
        "--blocking-type",
        help="Blocking type label as shown on the form (e.g., 'Sidewalk', 'Driveway')",
    )
    parser.add_argument("--name", help="Contact name (optional)")
    parser.add_argument("--email", help="Contact email (optional)")
    args = parser.parse_args()

    image_path = args.image
    if image_path and not Path(image_path).exists():
        raise SystemExit(f"Image not found: {image_path}")

    submit_311_report(
        address="123 Example St",
        plate_text=args.plate,
        make_model_label=args.vehicle,
        image_path=image_path,
        street_address=args.address,
        cross_street=args.cross,
        neighborhood=args.neighborhood,
        description=None,
        blocking_type=args.blocking_type,
        contact_name=args.name,
        contact_email=args.email,
    )


if __name__ == "__main__":
    main()


