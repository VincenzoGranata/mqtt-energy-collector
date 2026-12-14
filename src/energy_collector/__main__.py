"""Command line entry point: ``python -m energy_collector``."""

from __future__ import annotations

import argparse
import logging

from energy_collector import __version__
from energy_collector.config import load_settings
from energy_collector.service import CollectorService


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="energy-collector", description=__doc__)
    parser.add_argument("-c", "--config", help="path to YAML config (or set EC_CONFIG)")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    settings = load_settings(args.config)
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    CollectorService(settings).run()


if __name__ == "__main__":
    main()
