"""Disposable HA guest. Bridge the gateway socket only to this guest's loopback."""

import asyncio
import logging
import os
import signal
from pathlib import Path

from homeassistant import bootstrap, config_entries, core, loader, setup
from homeassistant.auth.const import GROUP_ID_READ_ONLY
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components.config import area_registry, device_registry
from homeassistant.components.config import entity_registry as entity_api
from homeassistant.helpers import entity_registry

CONFIG = Path('/config')
TOKEN = Path('/run/private/token')
SOCKET = '/run/display-ha/ha.sock'
HOST, PORT = '127.0.0.1', 8123


def publish(path, value):
    pending = path.with_suffix('.new')
    with os.fdopen(os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400), 'w') as file:
        file.write(value)
    pending.replace(path)


async def forward(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except ConnectionError:
        pass  # Either peer can reset the stream during revocation or shutdown.
    finally:
        writer.close()  # Propagate EOF even when the other direction is idle.


async def relay(reader, writer):
    upstream, downstream = await asyncio.open_connection(HOST, PORT)
    async with asyncio.TaskGroup() as pipes:
        pipes.create_task(forward(reader, downstream))
        pipes.create_task(forward(upstream, writer))


async def exercise(hass):
    registry = entity_registry.async_get(hass)

    def lamp(name, unique_id):
        return registry.async_get_or_create('light', 'demo', unique_id, suggested_object_id=name, original_name=name)

    first = lamp('rehearsal', 'first')
    other = lamp('unlisted', 'other')
    hass.states.async_set(first.entity_id, 'on', {'brightness': 204})
    hass.states.async_set(other.entity_id, 'off')
    user = await hass.auth.async_create_system_user('Rehearsal', group_ids=[GROUP_ID_READ_ONLY], local_only=True)
    assert user.local_only and not user.is_admin
    for entry in (first, other):
        assert user.permissions.check_entity(entry.entity_id, POLICY_READ)
        assert not user.permissions.check_entity(entry.entity_id, POLICY_CONTROL)

    async def issue():
        refresh = await hass.auth.async_create_refresh_token(user)
        await hass.async_add_executor_job(publish, TOKEN, hass.auth.async_create_access_token(refresh))
        return refresh

    async def wait_for(command):
        while not await hass.async_add_executor_job((CONFIG / command).exists):
            await asyncio.sleep(0.1)

    refresh = await issue()
    await hass.async_add_executor_job(publish, CONFIG / 'registry-id', first.id)
    await wait_for('change')
    hass.states.async_set(other.entity_id, 'on')
    hass.states.async_set(first.entity_id, 'unavailable')

    await wait_for('drop')
    await hass.async_add_executor_job(TOKEN.unlink)
    hass.auth.async_remove_refresh_token(refresh)  # HA closes the authenticated WebSocket.
    assert hass.auth.async_get_refresh_token(refresh.id) is None

    await wait_for('restore')
    renamed = registry.async_update_entity(first.entity_id, new_entity_id='light.renamed')
    assert renamed.id == first.id
    hass.states.async_remove(first.entity_id)
    hass.states.async_set(renamed.entity_id, 'off')
    # Reusing the old name must not redirect the fixed registry binding.
    replacement = lamp('rehearsal', 'replacement')
    assert replacement.entity_id == first.entity_id and replacement.id != first.id
    hass.states.async_set(replacement.entity_id, 'on')
    await issue()


async def main():
    stop = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    hass = core.HomeAssistant(str(CONFIG))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    config = {'http': {'server_host': [HOST], 'server_port': PORT}, 'websocket_api': {}}
    hass.config_entries = config_entries.ConfigEntries(hass, config)
    assert await bootstrap.async_load_base_functionality(hass)
    await bootstrap.async_process_ha_core_config(hass, {'time_zone': 'UTC', 'unit_system': 'metric'})
    for component in ('homeassistant', 'http', 'websocket_api'):
        assert await setup.async_setup_component(hass, component, config)
    for section in (area_registry, device_registry, entity_api):
        assert section.async_setup(hass)
    await hass.async_start()
    try:
        async with asyncio.TaskGroup() as connections:
            def accept(reader, writer):
                connections.create_task(relay(reader, writer))

            async with await asyncio.start_unix_server(accept, SOCKET) as server:
                try:
                    await exercise(hass)
                    await stop.wait()
                finally:
                    server.close_clients()
    finally:
        await hass.async_stop()


if __name__ == '__main__':
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    asyncio.run(asyncio.wait_for(main(), 120))
