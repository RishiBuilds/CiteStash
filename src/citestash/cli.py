import argparse
from importlib.metadata import version


def main() -> None:
    parser = argparse.ArgumentParser(prog="citestash", description=__doc__)
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version('citestash')}"
    )
    parser.parse_args()
    parser.print_help()
