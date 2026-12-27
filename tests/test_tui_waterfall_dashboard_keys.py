from __future__ import annotations

import asyncio

from textual.widgets import Static

from .test_tui_waterfall import (
    _app,
    _checkpoint,
    _gwf,
    _QueueClient,
    _wait_for_waterfall_close,
    _wait_for_waterfall_screen,
)

WIDE = "W/Esc Back | Space Pause/Resume | C Clear local history | Q Quit"
COMPACT = "W/Esc Back | Space Pause/Resume | C Clear | Q Quit"


def test_dashboard_waterfall_shortcuts_fit_and_reflow() -> None:
    async def exercise() -> None:
        client = _QueueClient([_checkpoint(), _gwf(2)])
        app = _app(lambda: client)
        # A screen can first open at the compact size without a resize event.
        async with app.run_test(size=(56, 18)) as pilot:
            previous = app.screen
            await pilot.press("w")
            pane = await _wait_for_waterfall_screen(app, pilot, expected_health="Frames: 1")
            keys = pane.query_one("#waterfall-keys", Static)
            assert keys.render_line(0).text.strip() == COMPACT

            # Dashboard padding uses one terminal column on each side.
            for width, expected in (
                (100, WIDE),
                (66, WIDE),
                (65, COMPACT),
                (56, COMPACT),
                (100, WIDE),
            ):
                await pilot.resize_terminal(width, 18)
                await pilot.pause()
                assert keys.content_size.width == width - 2
                assert keys.render_line(0).text.strip() == expected

            await pilot.press("w")
            await _wait_for_waterfall_close(app, pilot, client.closed)
            assert app.screen is previous
            assert not pane.reader.alive

    asyncio.run(exercise())
