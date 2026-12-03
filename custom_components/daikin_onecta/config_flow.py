"""Config flow for the Daikin platform."""

from collections.abc import Mapping
import logging
from typing import Any, cast, override

from homeassistant import config_entries
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry, ConfigFlowResult
from homeassistant.core import callback
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    TimeSelector,
)
import probatio

from daikin_onecta import (
    OnectaAccessTokenError,
    OnectaAuthenticationError,
    OnectaClient,
    OnectaRateLimitError,
    OnectaRequestError,
    get_account_id,
)

from .const import CONF_HOMEKIT_FAN_MODE_ALIASES, CONFIG_ENTRY_MINOR_VERSION, DOMAIN

OAUTH_SCOPES = [
    "openid",
    "onecta:basic.integration",
    "offline_access",
]

OPTIONS_SCHEMA = probatio.Schema(
    {
        probatio.Required("high_scan_interval", default=10): NumberSelector(
            NumberSelectorConfig(min=5, max=240, step=1),
        ),
        probatio.Required("low_scan_interval", default=30): NumberSelector(
            NumberSelectorConfig(min=10, max=240, step=1),
        ),
        probatio.Required("high_scan_start", default="07:00:00"): TimeSelector(),
        probatio.Required("low_scan_start", default="22:00:00"): TimeSelector(),
        probatio.Required("scan_ignore", default=30): NumberSelector(
            NumberSelectorConfig(min=20, max=300, step=1),
        ),
        probatio.Required(CONF_HOMEKIT_FAN_MODE_ALIASES, default=False): (
            BooleanSelector()
        ),
    }
)


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Handle Daikin Onecta polling options."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure cloud polling intervals."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA,
                self.config_entry.options,
            ),
        )


class FlowHandler(
    config_entry_oauth2_flow.AbstractOAuth2FlowHandler,
    domain=DOMAIN,
):
    """Handle a config flow."""

    # See https://developers.home-assistant.io/docs/core/platform/application_credentials/
    VERSION = 1
    MINOR_VERSION = CONFIG_ENTRY_MINOR_VERSION
    DOMAIN = DOMAIN

    @property
    @override
    def extra_authorize_data(self) -> dict[str, str]:
        """Extra data that needs to be appended to the authorize url."""
        return {"scope": " ".join(OAUTH_SCOPES)}

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Perform reauthentication after an authentication error."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm reauthentication and restart OAuth authorization."""
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_user()

    @override
    async def async_oauth_create_entry(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Create an OAuth config entry."""
        try:
            unique_id = get_account_id(data["token"]["access_token"])
        except KeyError, OnectaAccessTokenError:
            return self.async_abort(reason="invalid_token")

        await self.async_set_unique_id(unique_id)
        access_token = cast("str", data["token"]["access_token"])

        if self.source == SOURCE_REAUTH:
            reauth_entry = self._get_reauth_entry()
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            if (
                reason := await self._async_test_api_access(access_token)
            ) == "invalid_auth":
                return self.async_abort(reason="invalid_auth")
            # The update listener only applies polling options, because it also
            # runs on every token refresh, so schedule the reload explicitly.
            result = self.async_update_and_abort(reauth_entry, data_updates=data)
            self.hass.config_entries.async_schedule_reload(reauth_entry.entry_id)
            return result

        self._abort_if_unique_id_configured()

        if reason := await self._async_test_api_access(access_token):
            return self.async_abort(reason=reason)

        return await super().async_oauth_create_entry(data)

    async def _async_test_api_access(self, access_token: str) -> str | None:
        """Test the gateway API with the newly authorized token."""

        async def async_get_access_token() -> str:
            return access_token

        client = OnectaClient(
            async_get_clientsession(self.hass), async_get_access_token
        )
        try:
            await client.get_gateway_devices()
        except OnectaAuthenticationError:
            return "invalid_auth"
        except OnectaRateLimitError:
            return "rate_limited"
        except OnectaRequestError:
            return "cannot_connect"
        return None

    @property
    @override
    def logger(self) -> logging.Logger:
        """Return logger."""
        return logging.getLogger(__name__)

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowHandler:
        """Return the polling options flow."""
        return OptionsFlowHandler()
