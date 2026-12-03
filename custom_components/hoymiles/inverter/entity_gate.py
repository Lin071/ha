"""Create entities that only a later MQTT message justifies.

Every platform decides which entities to create during ``async_setup_entry``,
which on this integration happens before the device has necessarily said
anything: the capability set is built from retained MQTT payloads, and a device
that was offline (or connected over MQTTS, which publishes a strictly smaller
topic set) may have only part of them.

Refusing to create anything at that moment would leave a real device without
entities until the next restart, so the platforms hand the "what is justified
*now*" question to :func:`async_add_gated_entities` once and it is asked again
whenever the capability set grows.

The other half is removal, and it happens in two stages.

**First, everything goes.**  The moment the device announces a new connection on
``attributes`` it is about to republish its whole topic set, so every entity
standing on the page at that instant was justified by the *previous* connection
and is no longer evidence of anything.  They are all disabled in one sweep, and
``REBUILD_GRACE_SECONDS`` keeps new ones from appearing while the burst is
starting, so the page genuinely empties instead of flickering.

**Then the published topics put entities back.**  Each capability the device
proves again on this connection re-runs ``build()``, and the entities that
capability justifies reappear.  Nothing is invented: an entity that comes back
is one whose topic the device published again, and an entity whose topic never
came back simply stays off the page.

Disabling, rather than deleting the registry entry, is deliberate.  A registry
removal orphans the entity's long-term statistics for good, and this runs on
every reconnect - a device that flapped twice would destroy months of recorder
history.  A disabled entry keeps its statistics, its entity_id and its
customisations, so re-enabling is exact.  Home Assistant removes a disabled
entity from the state machine and from the platform by itself
(``Entity._async_process_registry_update_or_remove``), which is why the page
empties without this module ever calling ``async_remove`` on an entity; putting
one back is the only part that has to be done here, because Home Assistant does
*not* re-add an entity after it is re-enabled.

On top of that, anything the device never justifies on this connection is
deleted outright right after the burst has settled - that is the second stage,
and it is what ``stale()`` feeds.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Callable, Iterable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.entity_registry import RegistryEntryDisabler

from .const import DOMAIN
from .coordinator import HoymilesCoordinator

_LOGGER = logging.getLogger(__name__)

# How long the page is held empty after a sweep, before the entities the device
# re-publishes are allowed back.
#
# Measured, not guessed.  After a live ``attributes`` the device answers the
# online notice by re-declaring its whole object set within **1.5 s** (four
# units: last discovery config at +0.69 / +1.44 / +0.81 / +0.78 s, first state
# topic at +1.97 / +3.92 / +2.06 / +2.06 s).  The hold exists only so the sweep
# is actually observable: without it the wipe and the rebuild land in the same
# event loop tick and the page never appears to change.  A quarter of a second
# over the measured tail is enough for the user to see the page empty and fill
# again, and short enough that the entities are back before anyone notices they
# were gone.
REBUILD_GRACE_SECONDS: float = 3.0

# Returns every entity the *current* capability set justifies.  Called again on
# each capability change, so it must be free of side effects.
EntityFactory = Callable[[], Iterable[Entity]]

# Returns the entity key suffixes (``{DOMAIN}_{dev_id}_{key}``) this device does
# *not* justify any more.  Only consulted once the device has announced itself.
StaleKeys = Callable[[], set[str]]

# How many successive connections must fail to justify a statistics-bearing
# entity before its registry entry is deleted.  Deleting one orphans the
# statistics recorder data for good, and this integration decides "unjustified"
# from a burst it stops waiting for after ``SETTLE_SECONDS``.  Two is the
# smallest number that cannot be satisfied by a single slow or truncated
# connection, while still converging after a genuine firmware downgrade.
#
# Note that the *sweep* does not consult this: it disables entities instead of
# deleting them, so a wrong guess costs a re-enable rather than the recorder
# history.  Only the deletion below is irreversible, which is why only it is
# gated this way.
STATISTICS_MISS_CONFIRMATIONS: int = 2

# How long to let the device finish announcing its topic set before entities it
# never justified are deleted.  Measured: after a live ``attributes`` the device
# re-declares its whole object set within 1.5 s (last discovery config at +0.69 /
# +1.44 / +0.81 / +0.78 s, first state topic at +1.97 / +3.92 / +2.06 / +2.06 s
# on four units).  45 s keeps a very wide margin over that tail, because this
# value now only paces the irreversible part - the visible rebuild happens after
# ``REBUILD_GRACE_SECONDS``, so a slow settle no longer means a slow page.
SETTLE_SECONDS: float = 45.0


def _has_statistics(hass: HomeAssistant, entity_id: str) -> bool:
    """True when Home Assistant keeps long-term statistics for this entity.

    Read from the entity's current state rather than from its declaration, so it
    covers every class that opts in - ``measurement``, ``total`` and
    ``total_increasing`` alike - without this module having to mirror the list.

    Falls back to the registry entry when there is no live state, which is the
    normal case here: the sweep has just disabled every entity, so they are all
    absent from the state machine by the time stage two looks at them.  The
    registry entry survives a disable, and ``unit_of_measurement`` is only
    recorded for sensors that measure something - exactly the population that
    can carry statistics.
    """
    state = hass.states.get(entity_id)
    if state is not None:
        return "state_class" in state.attributes

    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    if entry is None:
        return False
    return entry.unit_of_measurement is not None


@callback
def async_add_gated_entities(
    coordinator: HoymilesCoordinator,
    async_add_entities: AddEntitiesCallback,
    build: EntityFactory,
    entry: ConfigEntry,
    *,
    hass: HomeAssistant | None = None,
    domain: str | None = None,
    stale: StaleKeys | None = None,
) -> None:
    """Add the entities the current capabilities justify, then keep watching.

    ``build`` takes no arguments and reads the coordinator itself.  An entity
    whose ``unique_id`` has already been handed over is skipped, which is what
    lets ``build`` stay a plain comprehension over the description table - the
    ones that are still unjustified simply are not returned.

    Nothing is recomputed while the capability set is unchanged: this
    integration's coordinator fires on every 1 s ``quick/state``, and building
    (then discarding) a few dozen entity objects once a second is not free.

    Pass ``hass``, ``domain`` and ``stale`` to enable the two destructive stages:
    the sweep that empties the page on every new connection, and the deletion of
    registry entries the device never justified.  Both run **once per
    connection**: the device re-publishes its whole topic set every time it links
    up, so each reconnect is a fresh statement of what it supports and deserves
    exactly one pass.  ``coordinator.session`` increments on a proven
    offline -> online transition, which is what "a new connection" means here.

    There is deliberately no repeating timer: capabilities only ever change on a
    connection boundary, and rescanning the registry every few seconds would cost
    CPU forever to find nothing.
    """
    # unique_id -> the entity object currently added to the platform.  An entry
    # is dropped the moment the entity is disabled or deleted, which is what
    # makes it re-addable: ``build()`` is free to hand the same key back on a
    # later connection and it will be added again.
    live: dict[str, Entity] = {}
    last: list[frozenset[str] | None] = [None]
    # The connection whose entities have already been swept and reconciled.  0
    # means "never", which is impossible for a real session (it starts at 1) and
    # so guarantees the first pass runs.
    session_done: list[int] = [0]
    # True while ``REBUILD_GRACE_SECONDS`` holds the page empty.  Adds are
    # suppressed for its duration so the sweep is visible rather than being
    # instantly undone by the models that are already being rebuilt.
    holding: list[bool] = [False]
    # The sweep/reconcile currently running.  It is cancelled when a newer
    # connection supersedes it and when the entry unloads - a task parked in
    # ``asyncio.sleep`` would otherwise outlive the integration and hold up Home
    # Assistant's shutdown.
    pending: list[asyncio.Task[None] | None] = [None]
    # ``unique_id`` -> how many consecutive connections ended without justifying
    # it.  Only consulted for entities that carry long-term statistics, which are
    # the one thing here that cannot be recovered: deleting such a registry entry
    # orphans its statistics, so one late or partial burst must not be enough.
    missed: dict[str, int] = {}

    @callback
    def _cancel_pending() -> None:
        if pending[0] is not None:
            pending[0].cancel()
            pending[0] = None
        holding[0] = False

    @callback
    def _flush() -> None:
        capabilities = coordinator.capabilities
        changed = capabilities != last[0]
        last[0] = capabilities

        # A new connection is the moment the whole set is thrown away.  It is
        # armed here, before anything is added, because the device has just
        # promised a new burst: nothing on the page describes *this* connection
        # yet, so nothing on the page survives.
        if (
            hass is not None
            and domain is not None
            and session_done[0] != coordinator.session
            and coordinator.connection_announced
        ):
            session_done[0] = coordinator.session
            _cancel_pending()
            holding[0] = True
            pending[0] = hass.async_create_task(
                _async_rebuild(
                    hass,
                    coordinator,
                    domain,
                    stale,
                    live,
                    missed,
                    coordinator.session,
                    holding,
                    _add,
                ),
                f"{DOMAIN} rebuild {domain} entities for {coordinator.dev_id}",
            )
            # ``_async_rebuild`` adds back whatever this connection justifies
            # once the page has been held empty, so there is nothing to add now.
            return

        if changed and not holding[0]:
            _add()

    @callback
    def _add() -> None:
        """Add every entity the capabilities justify that is not on the page.

        ``build()`` returns the entities for the current capability set, so this
        is where a topic the device re-published turns back into an entity.  An
        entity already in ``live`` is skipped - it is still added to the
        platform, and adding the same ``unique_id`` twice makes Home Assistant
        log a collision and drop the new object.
        """
        # An entity that is disabled in the registry is refused by Home
        # Assistant's own add path, so it has to be re-enabled first.  This is
        # the second half of the sweep: ``_async_rebuild`` disabled everything,
        # and each capability that comes back re-enables what it justifies.
        registry = er.async_get(hass) if hass is not None and domain is not None else None
        fresh: list[Entity] = []
        for entity in build():
            try:
                unique_id = entity.unique_id
            except Exception:  # noqa: BLE001 - an unnamed entity is a bug, not a crash
                unique_id = None
            if not unique_id or unique_id in live:
                continue
            if registry is not None and domain is not None:
                entity_id = registry.async_get_entity_id(domain, DOMAIN, unique_id)
                if entity_id is not None:
                    entry_ = registry.async_get(entity_id)
                    if entry_ is not None and entry_.disabled_by is not None:
                        registry.async_update_entity(entity_id, disabled_by=None)
            live[unique_id] = entity
            fresh.append(entity)

        if fresh:
            _LOGGER.warning(
                "Hoymiles %s: %d entities published on this connection (%s)",
                coordinator.dev_id,
                len(fresh),
                domain,
            )
            async_add_entities(fresh)

    _flush()
    entry.async_on_unload(coordinator.async_add_listener(_flush))
    # Two different lifetimes, and both have to cancel the running rebuild: a
    # config entry unload (reload, options change) and Home Assistant stopping.
    # The unload hook does NOT run on shutdown, which is how a task parked in
    # ``asyncio.sleep`` ends up delaying the shutdown and logging "was still
    # running after final writes shutdown stage".
    entry.async_on_unload(_cancel_pending)
    if hass is not None:
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, lambda _event: _cancel_pending())


async def _async_rebuild(
    hass: HomeAssistant,
    coordinator: HoymilesCoordinator,
    domain: str,
    stale: StaleKeys | None,
    live: dict[str, Entity],
    missed: dict[str, int],
    session: int,
    holding: list[bool],
    add: Callable[[], None],
) -> None:
    """Empty this device's page, then let the re-published topics fill it again.

    **Stage one, immediately.**  Every entity of this device is disabled.  The
    device has just announced a new connection, so all of them describe the
    previous one - and the topics behind them are about to be republished, which
    is what puts the ones this connection actually has back on the page.

    Disabling rather than deleting is what makes this safe to run on every
    reconnect: the registry entry, its ``entity_id``, its customisations and its
    long-term statistics all survive, so re-enabling restores the entity exactly
    as it was.  Home Assistant reacts to the registry update by removing the
    entity from the platform and the state machine itself, which is why nothing
    here calls ``async_remove``.

    **Stage two, after the burst.**  Once the device has settled, the entities it
    never justified are deleted for good.  Only entities *without* statistics are
    deleted on the first connection that fails to justify them: a registry
    removal orphans recorder history permanently, so a slow or truncated burst
    must not be enough.  A statistics-bearing entity survives until it has been
    unjustified on ``STATISTICS_MISS_CONFIRMATIONS`` successive connections.
    """
    try:
        registry = er.async_get(hass)
        capabilities = coordinator.capabilities
        swept = 0

        # ---- stage one: empty the page -------------------------------------
        for entry_ in list(registry.entities.values()):
            if entry_.domain != domain or entry_.platform != DOMAIN:
                continue
            if not (entry_.unique_id or "").startswith(f"{DOMAIN}_{coordinator.dev_id}_"):
                continue
            if entry_.disabled_by is not None:
                continue  # already off the page, nothing to do
            registry.async_update_entity(
                entry_.entity_id, disabled_by=RegistryEntryDisabler.INTEGRATION
            )
            live.pop(entry_.unique_id, None)
            swept += 1

        # Nothing was on this platform, so there is nothing to hold empty and
        # nothing to rebuild: the whole two-stage dance would only add latency to
        # a connection the device has already been served for.
        if not swept and not live:
            _LOGGER.debug(
                "%s %s (connection %d): no entities to clear, skipping rebuild",
                domain,
                coordinator.dev_id,
                session,
            )
            holding[0] = False
            add()
            return

        _LOGGER.warning(
            "Cleared %d %s entities for %s (connection %d); they will be added "
            "back as this connection publishes their topics",
            swept,
            domain,
            coordinator.dev_id,
            session,
        )

        # Hold the page empty long enough for the wipe to be a visible event
        # rather than a same-tick no-op, then let ``add`` run freely.
        await asyncio.sleep(REBUILD_GRACE_SECONDS)
        if coordinator.session != session:
            _LOGGER.debug("%s: skipping rebuild, a newer connection took over", domain)
            return
        holding[0] = False
        add()

        # ---- stage two: delete what this connection never justified --------
        if stale is None:
            return
        await asyncio.sleep(SETTLE_SECONDS)
        if coordinator.session != session:
            _LOGGER.debug("%s: skipping stale sweep, a newer connection took over", domain)
            return

        listed = set(stale())
        deleted = 0
        for entry_ in list(registry.entities.values()):
            if entry_.domain != domain or entry_.platform != DOMAIN:
                continue
            unique_id = entry_.unique_id or ""
            prefix = f"{DOMAIN}_{coordinator.dev_id}_"
            if not unique_id.startswith(prefix):
                continue
            if unique_id[len(prefix):] not in listed:
                continue
            if _has_statistics(hass, entry_.entity_id):
                seen = missed.get(unique_id, 0) + 1
                missed[unique_id] = seen
                if seen < STATISTICS_MISS_CONFIRMATIONS:
                    _LOGGER.warning(
                        "Keeping %s for now: it has long-term statistics and has "
                        "been unjustified on %d of %d connections needed",
                        entry_.entity_id,
                        seen,
                        STATISTICS_MISS_CONFIRMATIONS,
                    )
                    continue
            missed.pop(unique_id, None)
            _LOGGER.warning(
                "Removing %s: this device does not publish the topic it needs",
                entry_.entity_id,
            )
            live.pop(unique_id, None)
            registry.async_remove(entry_.entity_id)
            deleted += 1

        _LOGGER.warning(
            "Rebuilt %s %s (connection %d) against %d published topics (%s): "
            "%d cleared, %d deleted as unjustified, %d on the page now",
            domain,
            coordinator.dev_id,
            session,
            len(capabilities),
            ", ".join(sorted(capabilities)) or "none",
            swept,
            deleted,
            len(live),
        )
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - never break setup because of a registry
        _LOGGER.warning("Rebuilding %s entities failed", domain, exc_info=True)
    finally:
        holding[0] = False

