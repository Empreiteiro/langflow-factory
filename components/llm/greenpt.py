from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from lfx.base.models.model import LCModelComponent
from lfx.field_typing import LanguageModel
from lfx.io import DropdownInput, SecretStrInput


class GreenPTComponent(LCModelComponent):
    display_name = "GreenPT"
    description = "Use GreenPT's EU chat endpoint with a message or a downstream agent."
    documentation = "https://docs.greenpt.ai/model-cards"
    icon = "message-circle"
    name = "GreenPT"
    model_provider_id = "greenpt"
    version = "1.0.0"

    MODELS = ["deepseek-v4.1-flash-1214", "glm-5.4"]
    inputs = [
        DropdownInput(
            name="model",
            display_name="Model",
            options=MODELS,
            value=MODELS[0],
            info="Both models accept API credits. A coding plan only covers the DeepSeek model.",
            required=True,
        ),
        SecretStrInput(name="api_key", display_name="GreenPT API Key", required=True),
        *LCModelComponent._base_inputs,
    ]

    def build_model(self) -> LanguageModel:
        key = self.api_key.get_secret_value() if isinstance(self.api_key, SecretStr) else self.api_key
        if not key or not key.strip():
            self.log("Missing GreenPT API key.")
            raise ValueError("A GreenPT API key is required.")
        if self.model not in self.MODELS:
            self.log("Unsupported GreenPT model.")
            raise ValueError("Select a supported GreenPT model.")

        return ChatOpenAI(
            model=self.model,
            api_key=SecretStr(key.strip()),
            base_url="https://api.greenpt.ai/v1",
            streaming=self.stream,
            use_responses_api=False,
        )
