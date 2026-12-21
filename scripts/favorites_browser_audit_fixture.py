"""Serve the normal Favorites UI with a disposable synthetic profile."""

import argparse
from pathlib import Path

import uvicorn

from scripts.generate_web_dashboard_screenshots import DemoDaemonApiClient
from sds200.favorites_profile_store import (
    FavoritesProfileCompatibility,
    FavoritesProfileStore,
)
from sds200.favorites_storage import FavoritesStorageDocument, FavoritesStorageSnapshot
from sds200.web_auth import WebDashboardAuthentication
from sds200.web_dashboard import create_web_dashboard_app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=("edit", "read-only"))
    parser.add_argument("certificates", type=Path)
    args = parser.parse_args()
    fixture = Path("tests/fixtures/favorites")
    catalog = (fixture / "synthetic-f_list.cfg").read_bytes()
    hpd = (fixture / "synthetic-favorites.hpd").read_bytes()
    conventional = next(
        line for line in hpd.splitlines(keepends=True) if line.startswith(b"C-Freq\t")
    )
    off = conventional.replace(b"Synthetic Channel", b"Off channel", 1)
    color = conventional.replace(b"\tOff\tAuto\tOff\tOn\t", b"\t8\t7\tCyan\tFast Blink\t", 1)
    baseline = hpd.replace(conventional, color + off, 1)
    store = FavoritesProfileStore(
        args.root / "profiles", token_factory=lambda: "profile_identifier_000001"
    )
    store.create_profile(
        "Synthetic profile",
        FavoritesProfileCompatibility.SDS100,
        FavoritesStorageSnapshot(catalog, (FavoritesStorageDocument("f_000001.hpd", baseline),)),
    )

    app = create_web_dashboard_app(
        DemoDaemonApiClient,
        lan_authentication=WebDashboardAuthentication(
            "synthetic favorites operator",
            f"https://127.0.0.1:{args.port}",
            display_password="synthetic favorites display",
        ),
        favorites_profile_store=store,
        favorites_profile_editing=args.mode == "edit",
    )

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        ssl_keyfile=args.certificates / "key.pem",
        ssl_certfile=args.certificates / "cert.pem",
        proxy_headers=False,
        log_level="warning",
        access_log=False,
    )


if __name__ == "__main__":
    main()
