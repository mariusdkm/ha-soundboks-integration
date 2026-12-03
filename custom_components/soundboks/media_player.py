"""The speaker as a media player: on/off, volume, mute, sound mode and the active inputs.

With the sound-modes-as-sources option it poses as a receiver whose inputs are the sound profiles,
because HomeKit only offers an input picker, built from the source list, for TVs and receivers.
"""

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_SOUND_MODES_AS_SOURCES, CONF_TURN_ON_ENTITY, DOMAIN
from .coordinator import SoundboksConfigEntry, SoundboksCoordinator
from .entity import SoundboksEntity, describe_inputs
from .protocol import SoundProfile, level_to_raw, raw_to_level

# The sound profiles as sound modes, named like the SOUNDBOKS app does
SOUND_MODES = {
    SoundProfile.POWER: "Power",
    SoundProfile.BASS_PLUS: "Bass+",
    SoundProfile.INDOOR: "Indoor",
    SoundProfile.CUSTOM: "Custom",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SoundboksConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([SoundboksMediaPlayer(entry.runtime_data)])


class SoundboksMediaPlayer(SoundboksEntity, MediaPlayerEntity):
    _attr_name = None  # the device's name
    _base_features = (
        MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.SELECT_SOUND_MODE
        | MediaPlayerEntityFeature.TURN_OFF
    )
    _attr_volume_step = 0.05

    def __init__(self, coordinator: SoundboksCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = coordinator.address
        self._attr_sound_mode_list = list(SOUND_MODES.values())

    @property
    def _sound_modes_as_sources(self) -> bool:
        return bool(self.coordinator.config_entry.options.get(CONF_SOUND_MODES_AS_SOURCES))

    @property
    def device_class(self) -> MediaPlayerDeviceClass:
        if self._sound_modes_as_sources:
            return MediaPlayerDeviceClass.RECEIVER
        return MediaPlayerDeviceClass.SPEAKER

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        features = self._base_features
        if self._sound_modes_as_sources:
            features |= MediaPlayerEntityFeature.SELECT_SOURCE
        # The speaker can't wake itself: turning on needs a configured helper
        if self._turn_on_entity is not None or self.coordinator.power_switch is not None:
            features |= MediaPlayerEntityFeature.TURN_ON
        return features

    @property
    def _turn_on_entity(self) -> str | None:
        return self.coordinator.config_entry.options.get(CONF_TURN_ON_ENTITY)

    @property
    def available(self) -> bool:
        # An absent speaker is off, not unavailable: it can't be reached either way
        return True

    @property
    def state(self) -> MediaPlayerState:
        return MediaPlayerState.ON if self.coordinator.present else MediaPlayerState.OFF

    @property
    def volume_level(self) -> float | None:
        data = self.coordinator.data
        return raw_to_level(data.volume) if data is not None else None

    @property
    def is_volume_muted(self) -> bool | None:
        data = self.coordinator.data
        return data.volume == 0 if data is not None else None

    @property
    def sound_mode(self) -> str | None:
        data = self.coordinator.data
        return SOUND_MODES[data.profile] if data is not None else None

    @property
    def source(self) -> str | None:
        if self._sound_modes_as_sources:
            return self.sound_mode
        data = self.coordinator.data
        return describe_inputs(data.inputs) if data is not None else None

    @property
    def source_list(self) -> list[str] | None:
        return self.sound_mode_list if self._sound_modes_as_sources else None

    async def async_set_volume_level(self, volume: float) -> None:
        await self.coordinator.async_set_volume(level_to_raw(volume))

    async def async_mute_volume(self, mute: bool) -> None:
        await self.coordinator.async_set_muted(mute)

    async def async_select_sound_mode(self, sound_mode: str) -> None:
        profile = next((p for p, name in SOUND_MODES.items() if name == sound_mode), None)
        if profile is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_sound_mode",
                translation_placeholders={"sound_mode": sound_mode},
            )
        await self.coordinator.async_set_profile(profile)

    async def async_select_source(self, source: str) -> None:
        # Only offered with the sound-modes-as-sources option, so a source is a sound mode
        await self.async_select_sound_mode(source)

    async def async_turn_on(self) -> None:
        # Stays off until the speaker actually advertises
        if self.coordinator.power_switch is not None:
            await self.coordinator.async_power_on(self._context)
            return
        entity_id = self._turn_on_entity
        if entity_id is None:
            return
        if self.hass.states.get(entity_id) is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="entity_missing",
                translation_placeholders={"entity_id": entity_id},
            )
        domain = entity_id.partition(".")[0]
        service = "turn_on" if domain == "script" else "press"
        await self.hass.services.async_call(
            domain, service, {ATTR_ENTITY_ID: entity_id}, blocking=True, context=self._context
        )

    async def async_turn_off(self) -> None:
        await self.coordinator.async_power_off(self._context)
