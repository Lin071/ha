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

The other half is removal.  A device publishes **all** of its topics in one
burst when it connects, so the set it announced *is* the feature set it has.
Right after that burst has settled, the entities the device never justified are
dropped.  This happens once per connection - not on a repeating timer, and not
only once per Home Assistant process.  A device that reconnects with fewer
topics (which is exactly what a unit linking over MQTTS does) loses the entities
those topics used to justify.

Anything that arrives during a connection is purely additive, which is what
"show whatever the device publishes" means in practice.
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

from .const import DOMAIN
from .coordinator import HoymilesCoordinator

_LOGGER = logging.getLogger(__name__)

# How long to let the device finish announcing its topic set before entries are
# reconciled, and how long to let the entity registry settle before anything is
# removed: ``async_add_entities`` returns before the entities are registered, so
# a removal issued in the same tick races the add that is still in flight and
# loses.
#
# Measured, not guessed.  After a live ``attributes`` the device answers the
# online notice by re-declaring its whole object set within **1.5 s** (four
# units: last config at +0.69 / +1.44 / +0.81 / +0.78 s, first state topic at
# +1.97 / +3.92 / +2.06 / +2.06 s).  The old 150 s window was sized for a design
# that had to survive a slow round trip; with the burst that fast it only meant
# an unjustified entity stayed on the page for two and a half minutes after the
# user had already seen the page.  ``SETTLE_SECONDS`` keeps a wide margin over
# the measured 1.5 s while still being short enough to matter, and the reconcile
# abandons itself the moment the session moves, so a reconnect can never make it
# work from stale evidence.
SETTLE_SECONDS: float = 45.0

# How many successive connections must fail to justify a statistics-bearing
# entity before its registry entry is removed.  Removing one orphans the
# statistics recorder data for good, and this integration decides "unjustified"
# from a burst it stops waiting for after ``SETTLE_SECONDS``.  Two is the
# smallest number that cannot be satisfied by a single slow or truncated
# connection, while still converging after a genuine firmware downgrade.
STATISTICS_MISS_CONFIRMATIONS: int = 2


def _has_statistics(hass: HomeAssistant, entity_id: str) -> bool:
    """True when Home Assistant keeps long-term statistics for this entity.

    Read from the entity's current state rather than from its declaration, so it
    covers every class that opts in - ``measurement``, ``total`` and
    ``total_increasing`` alike - without this module having to mirror the list.

    Deliberately conservative in both directions: an entity whose state is
    currently unavailable reports no ``state_class`` and would look like one
    without statistics.  That can only make the caller *more* willing to delete,
    so the state is not trusted alone - the ``unavailable`` case falls back to
    matching the object's own registry entry, which survives restarts and
    outlives the moment the entity happens to be unavailable.
    """
    state = hass.states.get(entity_id)
    if state is not None:
        return "state_class" in state.attributes

    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    if entry is None:
        return False
    # No live state object: the entity has not been added yet in this process.
    # ``unit_of_measurement`` is recorded in the registry entry and is only set
    # for sensors that measure something, which is exactly the population that
    # can carry statistics.
    return entry.unit_of_measurement is not None

# Returns every entity the *current* capability set justifies.  Called again on
# each capability change, so it must be free of side effects.
EntityFactory = Callable[[], Iterable[Entity]]

# Returns the entity key suffixes (``{DOMAIN}_{dev_id}_{key}``) this device does
# *not* justify any more.  Only consulted once the device has announced itself.
StaleKeys = Callable[[], set[str]]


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

    Pass ``hass``, ``domain`` and ``stale`` to also remove registry entries the
    device never announced.  That reconciliation runs **once per connection**:
    the device re-publishes its whole topic set every time it links up, so each
    reconnect is a fresh statement of what it supports and deserves exactly one
    check.  ``coordinator.session`` increments on a proven offline -> online
    transition, which is what "a new connection" means here.

    There is deliberately no repeating timer: capabilities only ever change on a
    connection boundary, and rescanning the registry every few seconds would cost
    CPU forever to find nothing.
    """
    # unique_id -> the live entity, so a stale one can be taken out of the state
    # machine properly (deleting the registry entry alone would leave an orphan)
    # and re-added later if the device publishes its topic again.
    live: dict[str, Entity] = {}
    last: list[frozenset[str] | None] = [None]
    # The connection whose registry state has already been reconciled.  0 means
    # "never", which is impossible for a real session (it starts at 1) and so
    # guarantees the first pass runs.
    reconciled: list[int] = [0]
    # ``unique_id`` -> how many consecutive connections ended without justifying
    # it.  Only consulted for entities that carry long-term statistics, which are
    # the one thing here that cannot be recovered: deleting such a registry entry
    # orphans its statistics, so one late or partial burst must not be enough.
    missed: dict[str, int] = {}
    # The reconcile currently sleeping it out.  It is cancelled when a newer
    # connection supersedes it and when the entry unloads - a task parked in
    # ``SETTLE_SECONDS`` of ``asyncio.sleep`` would otherwise outlive the
    # integration and hold up Home Assistant's shutdown.
    pending: list[asyncio.Task[None] | None] = [None]

    @callback
    def _cancel_pending() -> None:
        if pending[0] is not None:
            pending[0].cancel()
            pending[0] = None

    @callback
    def _flush() -> None:
        capabilities = coordinator.capabilities
        changed = capabilities != last[0]
        last[0] = capabilities

        if changed:
            fresh: list[Entity] = []
            for entity in build():
                try:
                    unique_id = entity.unique_id
                except Exception:  # noqa: BLE001 - an unnamed entity is a bug, not a crash
                    unique_id = None
                if not unique_id or unique_id in live:
                    continue
                live[unique_id] = entity
                fresh.append(entity)

            if fresh:
                _LOGGER.debug(
                    "Hoymiles %s: adding %d entities after its capabilities changed",
                    coordinator.dev_id,
                    len(fresh),
                )
                async_add_entities(fresh)

        # Reconciliation is destructive, so it waits until the device has
        # *proven* that a connection was re-established, and runs at most once
        # per connection.  ``capabilities_known`` alone is not that proof: a
        # freshly started Home Assistant knows ``quick_state`` from the very
        # first second and nothing else, and reconciling against that snapshot
        # would delete every entity of the integration.  ``connection_announced``
        # only turns true once the device published a live ``attributes``, which
        # is the point at which the burst it is going to send has begun.
        if (
            hass is None
            or domain is None
            or stale is None
            or reconciled[0] == coordinator.session
            or not coordinator.capabilities_known
            or not coordinator.connection_announced
        ):
            return
        reconciled[0] = coordinator.session
        _cancel_pending()
        pending[0] = hass.async_create_task(
            _async_reconcile(
                hass, coordinator, domain, stale, live, coordinator.session, missed
            ),
            f"{DOMAIN} reconcile {domain} entities for {coordinator.dev_id}",
        )

    _flush()
    entry.async_on_unload(coordinator.async_add_listener(_flush))
    # Two different lifetimes, and both have to cancel the sleeping reconcile: a
    # config entry unload (reload, options change) and Home Assistant stopping.
    # The unload hook does NOT run on shutdown, which is how a task parked in
    # ``SETTLE_SECONDS`` of ``asyncio.sleep`` ends up delaying the shutdown and
    # logging "was still running after final writes shutdown stage".
    entry.async_on_unload(_cancel_pending)
    if hass is not None:
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, lambda _event: _cancel_pending())


async def _async_reconcile(
    hass: HomeAssistant,
    coordinator: HoymilesCoordinator,
    domain: str,
    stale: StaleKeys,
    live: dict[str, Entity],
    session: int,
    missed: dict[str, int],
) -> None:
    """Remove the entities this device no longer justifies, once per connection.

    ``missed`` counts, per ``unique_id``, how many consecutive connections ended
    without justifying that entity.  It exists for exactly one reason: an entity
    with long-term statistics is destroyed for good by a registry removal, and
    this integration measures ``attributes`` -> full topic set at ~1.5 s while
    giving it ``SETTLE_SECONDS``.  A device that is merely slow, or whose burst
    was cut short, must therefore not be enough on its own - a statistics-bearing
    entity needs ``STATISTICS_MISS_CONFIRMATIONS`` successive connections before
    it is treated as genuinely gone.  Entities without statistics are removed on
    the first pass, because re-creating them costs nothing.
    """
    try:
        await asyncio.sleep(SETTLE_SECONDS)

        if coordinator.session != session:
            # The device reconnected while we waited.  That connection armed its
            # own pass with a newer topic set, so this one is working from stale
            # evidence and must not delete anything.
            _LOGGER.debug(
                "%s: skipping reconciliation, a newer connection took over", domain
            )
            return

        registry = er.async_get(hass)
        capabilities = coordinator.capabilities
        candidates = sorted(stale())
        removed = 0
        deferred = 0
        for key in candidates:
            unique_id = f"{DOMAIN}_{coordinator.dev_id}_{key}"
            entity_id = registry.async_get_entity_id(domain, DOMAIN, unique_id)
            if entity_id is None:
                continue
            if _has_statistics(hass, entity_id):
                seen = missed.get(unique_id, 0) + 1
                missed[unique_id] = seen
                if seen < STATISTICS_MISS_CONFIRMATIONS:
                    _LOGGER.warning(
                        "Keeping %s for now: it has long-term statistics and has "
                        "been unjustified on %d of %d connections needed",
                        entity_id,
                        seen,
                        STATISTICS_MISS_CONFIRMATIONS,
                    )
                    deferred += 1
                    continue
            missed.pop(unique_id, None)
            _LOGGER.warning(
                "Removing %s: this device does not publish the topic it needs",
                entity_id,
            )
            registry.async_remove(entity_id)
            live.pop(unique_id, None)
            removed += 1
        _LOGGER.warning(
            "Reconciled %s %s (connection %d) against %d announced topics "
            "(%s): %d candidates, %d removed, %d kept for statistics",
            domain,
            coordinator.dev_id,
            session,
            len(capabilities),
            ", ".join(sorted(capabilities)) or "none",
            len(candidates),
            removed,
            deferred,
        )
    except Exception:  # noqa: BLE001 - never break setup because of a registry
        _LOGGER.debug("Reconciling %s entities failed", domain, exc_info=True)
