from __future__ import annotations

import argparse
from pathlib import Path, PurePosixPath


PROJECT_ROOT = Path(__file__).resolve().parent
PROPOSAL_ROOT = PurePosixPath("generated/agentic/proposals")
APPROVED_NEW_FILE_TOP_LEVELS = {"generated", "frontend", "backend"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Promote a generated agentic proposal artifact into its real repo target path."
    )
    parser.add_argument(
        "proposal_path",
        help="Path to a proposal file under generated/agentic/proposals/.",
    )
    parser.add_argument(
        "--target-path",
        help="Optional explicit repo-relative target path. Defaults to stripping generated/agentic/proposals/ prefix.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the resolved source/target without writing files.",
    )
    return parser.parse_args()


def normalize_relative_path(value: str) -> PurePosixPath:
    candidate = (value or "").strip().replace("\\", "/")
    while candidate.startswith("./"):
        candidate = candidate[2:]
    if not candidate:
        raise ValueError("Path must not be empty.")

    normalized = PurePosixPath(candidate)
    if normalized.is_absolute() or ".." in normalized.parts:
        raise ValueError(f"Unsafe relative path: {value}")
    return normalized


def resolve_proposal_path(proposal_path: str) -> PurePosixPath:
    normalized = normalize_relative_path(proposal_path)
    if normalized.parts[: len(PROPOSAL_ROOT.parts)] != PROPOSAL_ROOT.parts:
        raise ValueError("Proposal path must live under generated/agentic/proposals/.")
    return normalized


def infer_target_path(proposal_relative: PurePosixPath) -> PurePosixPath:
    target_parts = proposal_relative.parts[len(PROPOSAL_ROOT.parts) :]
    if not target_parts:
        raise ValueError("Could not infer target path from proposal path.")
    return PurePosixPath(*target_parts)


def validate_target_path(target_relative: PurePosixPath, project_root: Path) -> Path:
    target_path = project_root.joinpath(*target_relative.parts)
    if target_path.exists():
        return target_path

    top_level = target_relative.parts[0] if target_relative.parts else ""
    if top_level not in APPROVED_NEW_FILE_TOP_LEVELS:
        raise ValueError(
            "Refusing to create a new file outside approved top-level directories: "
            f"{', '.join(sorted(APPROVED_NEW_FILE_TOP_LEVELS))}"
        )
    return target_path


def main() -> None:
    args = parse_args()

    proposal_relative = resolve_proposal_path(args.proposal_path)
    proposal_path = PROJECT_ROOT.joinpath(*proposal_relative.parts)
    if not proposal_path.exists():
        raise FileNotFoundError(f"Proposal file not found: {proposal_path}")
    if not proposal_path.is_file():
        raise ValueError(f"Proposal path is not a file: {proposal_path}")

    target_relative = (
        normalize_relative_path(args.target_path) if args.target_path else infer_target_path(proposal_relative)
    )
    target_path = validate_target_path(target_relative, PROJECT_ROOT)

    print(f"Proposal: {proposal_path}")
    print(f"Target:   {target_path}")

    if args.dry_run:
        print("Dry run only. No files were written.")
        return

    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(proposal_path.read_text(encoding="utf-8"), encoding="utf-8")
    print("Promotion applied.")


if __name__ == "__main__":
    main()
