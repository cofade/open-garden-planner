"""Agent API tools: the shared sun clock (#824, ADR-084).

The simulated date and time that drive the sun, the shadows and the 3D light, and the
animation and Hours of Sun map of the sun toolbar (``ui/operations/sun_clock.py``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio
from pydantic import StrictBool

from open_garden_planner.core.agent.app_state_schema import SunClock, SunClockResult

if TYPE_CHECKING:
    from open_garden_planner.agent_api.providers import OperationDispatcher
    from open_garden_planner.agent_api.registry import Registrar


def register(r: Registrar, providers: OperationDispatcher) -> None:
    """Register the sun-clock tools on ``r``."""

    @r.tool(effect="read", gate="open", toolset="view")
    async def get_sun_clock() -> SunClock:
        """Read the simulated date and time the sun, shadows and 3D light use.

        date is the plan date and time the time of day (24-hour HH:MM) in the plan's own
        time zone (time_zone: the IANA name from the garden location, or null when the plan
        follows the computer). It is the user's simulation, not today: it starts at the
        current time and is moved with the sun toolbar. animation says whether the sun
        animation plays, in which mode ('day' or 'year') and at which speed;
        hours_of_sun_map says whether the Hours of Sun map is on; location_set is false
        when the plan has no garden location (see set_garden_location), in which case there
        is no sun. tour_recording is true while a 3D camera tour moves the clock.
        """
        result = await anyio.to_thread.run_sync(lambda: providers.call("get_sun_clock"))
        return SunClock(**result)

    if r.writes_active:

        @r.tool(effect="view", gate="write_token", toolset="view",
                additive=False, idempotent=False)
        async def set_sun_clock(
            date: str | None = None,
            time: str | None = None,
            animate: StrictBool | None = None,
            animation_mode: str | None = None,
            animation_speed: str | None = None,
            hours_of_sun_map: StrictBool | None = None,
        ) -> SunClockResult:
            """Move the simulated date and time, and drive the sun animation and map.

            Pass only what you want to change. date is ISO 'YYYY-MM-DD' (1971 to 2999) and
            time is 24-hour 'HH:MM', both in the plan's time zone (get_sun_clock names it);
            giving one keeps the other. It moves the shared clock the sun, shadows, plant
            growth and the 3D light follow, so it also moves the plan date that plant
            presence and growth are shown for. animate starts or stops the animation of the sun
            toolbar; animation_mode is 'day' (the sun across the day) or 'year' (the plan
            date through its year at this time of day); animation_speed is 'slow',
            'normal' or 'fast'; hours_of_sun_map switches the Hours of Sun map on or off.
            While the animation plays it keeps moving the clock: stop it (animate=false)
            before reading a fixed moment.

            None of this is an undo step or part of the plan file. The result is the clock
            afterwards (as get_sun_clock).

            A new date also ends a years-ahead jump of the 3D view (as any change of the
            date does): after it, set_3d_years_ahead(years=0) has nothing to go back to.

            Fails (nothing changes) when nothing is given, the date is not an ISO
            'YYYY-MM-DD' date in range, the time is not HH:MM, a switch is not true or
            false, a mode or speed is unknown, the Hours of Sun map
            is turned on while the plan has no garden location (set one first with
            set_garden_location), or a 3D camera tour is recording and moving the clock.

            Args:
                date: The plan date, 'YYYY-MM-DD'.
                time: The time of day, 'HH:MM'.
                animate: Start (true) or stop (false) the sun animation.
                animation_mode: 'day' or 'year'.
                animation_speed: 'slow', 'normal' or 'fast'.
                hours_of_sun_map: Turn the Hours of Sun map on or off.
            """
            result = await anyio.to_thread.run_sync(
                lambda: providers.call(
                    "set_sun_clock", date=date, time=time, animate=animate,
                    animation_mode=animation_mode, animation_speed=animation_speed,
                    hours_of_sun_map=hours_of_sun_map,
                )
            )
            return SunClockResult(**result)
