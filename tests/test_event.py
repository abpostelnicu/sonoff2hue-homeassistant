"""The event entities (decision 25): each switch's Press, from the runtime's press events, with the LAN on a fake
network and the lights in Home Assistant's state machine, and Home Assistant's trigger Button pressed on it (decision
41)."""

from datetime import datetime

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.event import ATTR_EVENT_TYPE, ATTR_EVENT_TYPES, EventDeviceClass
from homeassistant.const import ATTR_DEVICE_CLASS, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.sonoff2hue.const import DOMAIN

from .fakes import DEVICE_ID, OTHER_DEVICE_ID, Lan, Lights, entry, switch
from .platforms import PRESS, STATUS, TEST_TOGGLE, settle, start, state_of, tick

DESK_PRESS = "event.desk_press"


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """A configuration folder of each test's own: the automation integration writes its blueprints into it."""
    return hass_tmp_config_dir


def fired(at: datetime) -> str:
    """An event entity's state: the time of its last event, to the millisecond."""
    return at.isoformat(timespec="milliseconds")


@pytest.mark.usefixtures("lights")
async def test_press_fires_for_each_press_of_its_switch(
    hass: HomeAssistant, lan: Lan, freezer: FrozenDateTimeFactory
) -> None:
    await start(hass, entry(switch(), switch(OTHER_DEVICE_ID, "Desk", targets=["light.desk"])))

    press = state_of(hass, PRESS)
    assert press.state == STATE_UNKNOWN
    assert press.attributes[ATTR_DEVICE_CLASS] == EventDeviceClass.BUTTON
    assert press.attributes[ATTR_EVENT_TYPES] == ["single_press"]

    # The first broadcast is the baseline; the next one is a press.
    lan.broadcast(1)
    await settle()

    assert state_of(hass, PRESS).state == STATE_UNKNOWN

    pressed = dt_util.utcnow()
    lan.broadcast(2)
    await settle()

    press = state_of(hass, PRESS)
    assert press.state == fired(pressed)
    assert (press.attributes[ATTR_EVENT_TYPE], press.attributes["seq"]) == ("single_press", 2)

    # Another switch's press is its own.
    await tick(freezer, 1)
    lan.broadcast(7, OTHER_DEVICE_ID)
    lan.broadcast(8, OTHER_DEVICE_ID)
    await settle()

    assert state_of(hass, PRESS).state == fired(pressed)
    assert state_of(hass, DESK_PRESS).attributes["seq"] == 8

    # A repeated broadcast is no press.
    lan.broadcast(2)
    await settle()

    assert state_of(hass, PRESS).state == fired(pressed)

    await tick(freezer, 1)
    pressed = dt_util.utcnow()
    lan.broadcast(3)
    await settle()

    press = state_of(hass, PRESS)
    assert press.state == fired(pressed)
    assert press.attributes["seq"] == 3


@pytest.mark.usefixtures("lights")
async def test_press_fires_only_while_the_switches_run(
    hass: HomeAssistant, lan: Lan, freezer: FrozenDateTimeFactory
) -> None:
    """Its events are the presses that the runner acts on, as the toggle events have them: none while the configuration
    has errors."""
    await start(hass, entry(switch(targets=[" "])))
    await tick(freezer, 0.5)
    assert state_of(hass, STATUS).state == "invalid_config"

    lan.broadcast(1)
    lan.broadcast(2)
    await settle()

    assert state_of(hass, PRESS).state == STATE_UNKNOWN


@pytest.mark.parametrize("target", ["device", "area", "entity"])
async def test_button_pressed_fires_once_for_each_press(
    hass: HomeAssistant, lan: Lan, lights: Lights, freezer: FrozenDateTimeFactory, target: str
) -> None:
    """Home Assistant's trigger Button pressed fires on each press, with the switch's device, its area or Press itself
    as the target. Test toggle, a configuration entity, isn't one of the buttons of the device or the area."""
    lights.add("ceiling")
    config_entry = entry(switch())
    await start(hass, config_entry)
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, DEVICE_ID), config_entry.entry_id)
    assert device is not None
    area = ar.async_get(hass).async_create("Hallway")
    dr.async_get(hass).async_update_device(device.id, area_id=area.id)
    targets = {"device": {"device_id": device.id}, "area": {"area_id": area.id}, "entity": {"entity_id": PRESS}}
    runs = async_mock_service(hass, "test", "pressed")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "triggers": {"trigger": "button.pressed", "target": targets[target]},
                "actions": {
                    "action": "test.pressed",
                    "data": {"entity_id": "{{ trigger.entity_id }}", "seq": "{{ trigger.to_state.attributes.seq }}"},
                },
            }
        },
    )

    lan.broadcast(1)
    lan.broadcast(2)
    await settle()
    await tick(freezer, 1)
    lan.broadcast(3)
    await settle()
    await hass.services.async_call("button", "press", {"entity_id": TEST_TOGGLE}, blocking=True)
    await hass.async_block_till_done()

    assert [(run.data["entity_id"], run.data["seq"]) for run in runs] == [(PRESS, 2), (PRESS, 3)]


@pytest.mark.usefixtures("lights")
async def test_button_pressed_takes_every_press_as_a_single_press(hass: HomeAssistant, lan: Lan) -> None:
    """A MINIR4M doesn't tell a double press: Button pressed fires for each of two quick presses, and never with a
    number of presses above one."""
    await start(hass, entry(switch()))
    single = async_mock_service(hass, "test", "single")
    double = async_mock_service(hass, "test", "double")
    target = {"entity_id": PRESS}
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {"triggers": {"trigger": "button.pressed", "target": target}, "actions": {"action": "test.single"}},
                {
                    "triggers": {"trigger": "button.pressed", "target": target, "options": {"press_count": 2}},
                    "actions": {"action": "test.double"},
                },
            ]
        },
    )

    lan.broadcast(1)
    lan.broadcast(2)
    lan.broadcast(3)
    await settle()
    await hass.async_block_till_done()

    assert (len(single), len(double)) == (2, 0)
